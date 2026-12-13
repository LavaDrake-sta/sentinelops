"""Storing what agents send: metrics batches and log batches.

Idempotency: an agent re-sends a batch when it did not get our response (timeout,
connection reset) even though we may have stored it. Every snapshot is keyed by
(server_id, collected_at) and every log line by (server_id, dedup_key); duplicates are
skipped with ON CONFLICT DO NOTHING, so a retry is always safe.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AgentDuplicatedError
from app.models.alerts import Alert
from app.models.enums import AlertKind, ServerStatus, Severity
from app.models.logs import MAX_MESSAGE_LENGTH, LogEntry
from app.models.metrics import (
    CpuMetric,
    DiskMetric,
    MemoryMetric,
    MetricSnapshot,
    NetworkMetric,
    ProcessMetric,
    ServiceStatusMetric,
)
from app.models.server import Agent, Server
from app.schemas.agent_api import AgentInfoIn, IngestResult, LogBatchIn, MetricsBatchIn
from app.services.security import apply_security_state

logger = logging.getLogger(__name__)

# A server that sends data is at least "healthy"; warning/critical are set by alerts.
_REVIVED_STATUSES = (ServerStatus.PENDING, ServerStatus.OFFLINE)


async def _raise_duplicate_alert(
    session: AsyncSession, server_id: uuid.UUID, bound: str, seen: str
) -> None:
    """Separate transaction: the ingestion is rejected, but the alert must persist."""
    stmt = (
        pg_insert(Alert)
        .values(
            kind=AlertKind.SYSTEM,
            server_id=server_id,
            resource_key="agent",
            dedup_key=f"system:duplicate_agent:{server_id}",
            severity=Severity.CRITICAL,
            title="Agent credential used by two machines",
            details={"bound_machine_id": bound, "rejected_machine_id": seen},
        )
        .on_conflict_do_nothing()
    )
    await session.execute(stmt)
    await session.commit()


async def _verify_identity(session: AsyncSession, agent: Agent, info: AgentInfoIn) -> None:
    """One agent per machine: bind the token to the first machine that uses it, and
    refuse any other machine presenting the same token."""
    if info.machine_id is None:
        return
    if agent.machine_id is None:
        agent.machine_id = info.machine_id
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise AgentDuplicatedError("This machine already reports as another server") from exc
    elif agent.machine_id != info.machine_id:
        # Copy plain values first: rollback() expires ORM objects, and reloading them
        # lazily would be synchronous IO, which an async session does not allow.
        server_id, bound = agent.server_id, agent.machine_id
        logger.warning(
            "duplicate_agent_rejected",
            extra={"server_id": str(server_id), "machine_id": info.machine_id},
        )
        await session.rollback()
        await _raise_duplicate_alert(session, server_id, bound, info.machine_id)
        raise AgentDuplicatedError(
            "This agent token is bound to a different machine. "
            "Each server needs its own token; issue a new one for this machine."
        )


@dataclass(frozen=True)
class MetricsOutcome:
    result: IngestResult
    server_id: uuid.UUID
    status_changed: bool
    security_events: int = 0


async def ingest_metrics(
    session: AsyncSession, agent: Agent, batch: MetricsBatchIn, ip: str | None
) -> MetricsOutcome:
    await _verify_identity(session, agent, batch.agent)
    server_id = agent.server_id
    accepted = 0

    for snap in batch.snapshots:
        snapshot_id = await session.scalar(
            pg_insert(MetricSnapshot)
            .values(
                server_id=server_id,
                collected_at=snap.collected_at,
                uptime_seconds=snap.uptime_seconds,
                collector_errors=snap.collector_errors,
                top_processes=[p.model_dump() for p in snap.top_processes],
            )
            .on_conflict_do_nothing(index_elements=["server_id", "collected_at"])
            .returning(MetricSnapshot.id)
        )
        if snapshot_id is None:
            continue  # already stored by an earlier attempt
        accepted += 1
        common: dict[str, Any] = {
            "snapshot_id": snapshot_id,
            "server_id": server_id,
            "collected_at": snap.collected_at,
        }
        if snap.cpu is not None:
            await session.execute(insert(CpuMetric).values(**common, **snap.cpu.model_dump()))
        if snap.memory is not None:
            await session.execute(insert(MemoryMetric).values(**common, **snap.memory.model_dump()))
        for model, rows in (
            (DiskMetric, snap.disks),
            (NetworkMetric, snap.network),
            (ProcessMetric, snap.processes),
            (ServiceStatusMetric, snap.services),
        ):
            if rows:
                await session.execute(
                    insert(model), [{**common, **row.model_dump()} for row in rows]
                )

    # Security state: compare only the newest state in the batch with the stored one.
    with_security = [s for s in batch.snapshots if s.security is not None]
    security_events = 0
    if with_security:
        newest = max(with_security, key=lambda s: s.collected_at)
        assert newest.security is not None  # noqa: S101 - filtered above
        security_events = await apply_security_state(
            session, server_id, newest.collected_at, newest.security
        )

    now = datetime.now(UTC)
    info = batch.agent
    await session.execute(
        update(Agent)
        .where(Agent.id == agent.id)
        .values(
            hostname=info.hostname,
            agent_version=info.agent_version,
            platform=info.platform,
            platform_release=info.platform_release,
            boot_time=info.boot_time,
            # The agent's local recovery allowlist can change whenever it restarts.
            recovery_capabilities=info.recovery.model_dump() if info.recovery else None,
            scope=info.scope.model_dump() if info.scope else None,
            delivery=info.delivery.model_dump() if info.delivery else None,
            last_seen_at=now,
            last_ip=ip,
        )
    )
    revived = await session.execute(
        update(Server)
        .where(Server.id == server_id, Server.status.in_(_REVIVED_STATUSES))
        .values(status=ServerStatus.HEALTHY)
        .returning(Server.id)
    )
    status_changed = revived.first() is not None
    await session.commit()
    return MetricsOutcome(
        result=IngestResult(accepted=accepted, duplicates=len(batch.snapshots) - accepted),
        server_id=server_id,
        status_changed=status_changed,
        security_events=security_events,
    )


async def ingest_logs(session: AsyncSession, agent: Agent, batch: LogBatchIn) -> IngestResult:
    rows = [
        {
            "server_id": agent.server_id,
            "source": entry.source,
            "source_name": entry.source_name,
            "level": entry.level,
            "message": entry.message[:MAX_MESSAGE_LENGTH],
            "logged_at": entry.logged_at,
            "dedup_key": entry.dedup_key,
        }
        for entry in batch.entries
    ]
    result = await session.execute(
        pg_insert(LogEntry)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["server_id", "dedup_key"])
        .returning(LogEntry.id)
    )
    accepted = len(result.scalars().all())
    await session.execute(
        update(Agent).where(Agent.id == agent.id).values(last_seen_at=datetime.now(UTC))
    )
    await session.commit()
    return IngestResult(accepted=accepted, duplicates=len(rows) - accepted)
