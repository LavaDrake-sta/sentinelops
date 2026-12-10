"""Incidents: list, read, review, delete (only after review)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.models.enums import IncidentStatus
from app.models.incidents import Incident
from app.schemas.common import Page
from app.schemas.incidents import IncidentSummary


async def list_incidents(
    session: AsyncSession,
    *,
    status: IncidentStatus | None,
    server_id: uuid.UUID | None,
    since: datetime | None,
    limit: int,
    offset: int,
) -> Page[IncidentSummary]:
    conditions = []
    if status is not None:
        conditions.append(Incident.status == status)
    if server_id is not None:
        conditions.append(Incident.server_id == server_id)
    if since is not None:
        conditions.append(Incident.occurred_at >= since)
    total = await session.scalar(select(func.count()).select_from(Incident).where(*conditions))
    rows = await session.scalars(
        select(Incident)
        .where(*conditions)
        # Waiting for review first, then newest.
        .order_by(Incident.status.asc(), Incident.occurred_at.desc(), Incident.id)
        .limit(limit)
        .offset(offset)
    )
    return Page(
        items=[IncidentSummary.model_validate(r) for r in rows.all()],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )


async def get_incident(session: AsyncSession, incident_id: uuid.UUID) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError("Incident not found")
    return incident


async def review_incident(session: AsyncSession, incident_id: uuid.UUID, note: str) -> Incident:
    incident = await get_incident(session, incident_id)
    if incident.status is IncidentStatus.REVIEWED:
        raise ConflictError("This incident was already reviewed")
    incident.status = IncidentStatus.REVIEWED
    incident.review_note = note.strip()
    incident.reviewed_at = datetime.now(UTC)
    # reviewed_by_id is set from the logged-in user once authentication exists (Phase 8).
    await session.commit()
    return incident


async def delete_incident(session: AsyncSession, incident_id: uuid.UUID) -> None:
    incident = await get_incident(session, incident_id)
    if incident.status is not IncidentStatus.REVIEWED:
        raise ConflictError("Review this incident before deleting it")
    await session.delete(incident)
    try:
        await session.commit()
    except DBAPIError as exc:  # the database trigger is the last line of defence
        await session.rollback()
        raise ConflictError("Review this incident before deleting it") from exc
