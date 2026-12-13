"""Periodic jobs: heartbeat check and data retention."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ServerStatus
from app.models.logs import LogEntry
from app.models.metrics import MetricSnapshot
from app.models.security import SecurityEvent
from app.models.server import Agent, Server

logger = logging.getLogger(__name__)

RETENTION_BATCH = 5000


async def mark_offline_servers(
    session: AsyncSession, *, silent_for: timedelta, now: datetime | None = None
) -> list[str]:
    """Servers whose agent stopped reporting become `offline`.

    A missing heartbeat cannot be detected when data arrives - by definition nothing
    arrives - so it needs this periodic check. Returns the names of servers it changed.
    """
    cutoff = (now or datetime.now(UTC)) - silent_for
    silent = (
        select(Agent.server_id)
        .where(Agent.revoked_at.is_(None), Agent.last_seen_at < cutoff)
        .scalar_subquery()
    )
    result = await session.execute(
        update(Server)
        .where(
            Server.id.in_(silent),
            Server.status.not_in((ServerStatus.OFFLINE, ServerStatus.PENDING)),
        )
        .values(status=ServerStatus.OFFLINE)
        .returning(Server.name)
    )
    names = list(result.scalars().all())
    await session.commit()
    if names:
        logger.warning("servers_offline", extra={"servers": names})
    return names


async def purge_old_data(
    session: AsyncSession,
    *,
    metrics_days: int,
    logs_days: int,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete old metrics (children cascade) and logs, in batches.

    Batching keeps each transaction short, so retention never holds locks long enough
    to block ingestion. (At larger scale: partition by day and DROP PARTITION instead.)
    """
    now = now or datetime.now(UTC)
    removed = {"snapshots": 0, "logs": 0, "security_events": 0}
    for key, model, column, days in (
        ("snapshots", MetricSnapshot, MetricSnapshot.collected_at, metrics_days),
        ("logs", LogEntry, LogEntry.logged_at, logs_days),
        # Security events follow the log retention; incidents keep their own copy.
        ("security_events", SecurityEvent, SecurityEvent.occurred_at, logs_days),
    ):
        cutoff = now - timedelta(days=days)
        while True:
            batch = select(model.id).where(column < cutoff).limit(RETENTION_BATCH)
            result = await session.execute(delete(model).where(model.id.in_(batch)))
            await session.commit()
            deleted = result.rowcount or 0  # type: ignore[attr-defined]
            removed[key] += deleted
            if deleted < RETENTION_BATCH:
                break
    if any(removed.values()):
        logger.info("retention_purged", extra=removed)
    return removed
