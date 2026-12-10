"""Pin an incident when an alert opens on a server, with the server's state copied in."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import IncidentStatus, Severity
from app.models.incidents import Incident
from app.models.logs import LogEntry
from app.models.server import Server
from app.services.telemetry import latest_state

# Log lines kept with an incident: a few minutes before (the lead-up) and a little after
# (lines about the event itself that are shipped a few seconds later).
LOGS_BEFORE = timedelta(minutes=5)
LOGS_AFTER = timedelta(minutes=2)
MAX_LOG_LINES = 300


async def _logs_around(
    session: AsyncSession, server_id: uuid.UUID, at: datetime
) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(LogEntry)
        .where(
            LogEntry.server_id == server_id,
            LogEntry.logged_at >= at - LOGS_BEFORE,
            LogEntry.logged_at <= at + LOGS_AFTER,
        )
        .order_by(LogEntry.logged_at, LogEntry.id)
        .limit(MAX_LOG_LINES)
    )
    return [
        {
            "logged_at": r.logged_at.isoformat(),
            "level": r.level,
            "source": r.source,
            "source_name": r.source_name,
            "message": r.message,
        }
        for r in rows.all()
    ]


async def pin_incident(
    session: AsyncSession,
    *,
    alert_id: uuid.UUID,
    server_id: uuid.UUID,
    severity: Severity,
    title: str,
    rule_name: str | None,
    metric: str | None,
    trigger_value: float | None,
    threshold: float | None,
    at: datetime,
) -> Incident:
    server_name = await session.scalar(select(Server.name).where(Server.id == server_id))
    state = await latest_state(session, server_id)
    incident = Incident(
        alert_id=alert_id,
        server_id=server_id,
        server_name=server_name or "?",
        severity=severity,
        title=title,
        rule_name=rule_name,
        metric=metric,
        trigger_value=trigger_value,
        threshold=threshold,
        occurred_at=at,
        snapshot_at=state.collected_at,
        context=state.model_dump(mode="json", exclude={"collected_at"}),
        logs=await _logs_around(session, server_id, at),
    )
    session.add(incident)
    return incident


async def complete_incident_logs(session: AsyncSession, now: datetime) -> int:
    """Re-read the log window once it has closed, picking up late-shipped lines."""
    pending = await session.scalars(
        select(Incident).where(
            Incident.logs_complete.is_(False),
            Incident.server_id.is_not(None),
            Incident.occurred_at <= now - LOGS_AFTER,
        )
    )
    done = 0
    for incident in pending.all():
        assert incident.server_id is not None  # noqa: S101 - filtered above
        incident.logs = await _logs_around(session, incident.server_id, incident.occurred_at)
        incident.logs_complete = True
        done += 1
    return done


__all__ = ["IncidentStatus", "complete_incident_logs", "pin_incident"]
