"""Incidents: pinned events with the server's state at that moment. Phase 8 adds auth."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.enums import IncidentStatus
from app.schemas.common import Page
from app.schemas.incidents import IncidentRead, IncidentReview, IncidentSummary
from app.services import incidents as service

router = APIRouter(prefix="/v1", tags=["incidents"])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _changed(request: Request) -> None:
    await request.app.state.hub.publish({"type": "alerts.changed"})


@router.get("/incidents", response_model=Page[IncidentSummary])
async def list_incidents(
    session: Session,
    status_filter: Annotated[IncidentStatus | None, Query(alias="status")] = None,
    server_id: uuid.UUID | None = None,
    since: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[IncidentSummary]:
    return await service.list_incidents(
        session, status=status_filter, server_id=server_id, since=since, limit=limit, offset=offset
    )


@router.get("/incidents/{incident_id}", response_model=IncidentRead)
async def get_incident(incident_id: uuid.UUID, session: Session) -> IncidentRead:
    return IncidentRead.model_validate(await service.get_incident(session, incident_id))


@router.post("/incidents/{incident_id}/review", response_model=IncidentRead)
async def review_incident(
    incident_id: uuid.UUID, body: IncidentReview, session: Session, request: Request
) -> IncidentRead:
    incident = await service.review_incident(session, incident_id, body.note)
    await _changed(request)
    return IncidentRead.model_validate(incident)


@router.delete("/incidents/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_incident(incident_id: uuid.UUID, session: Session, request: Request) -> None:
    await service.delete_incident(session, incident_id)
    await _changed(request)
