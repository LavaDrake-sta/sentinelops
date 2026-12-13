"""Host security: per-server state, the event feed, a fleet overview."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.enums import SecurityEventKind
from app.schemas.security import FleetSecurity, SecurityEventPage, ServerSecurity
from app.services import security as service
from app.services.telemetry import _require_server

router = APIRouter(prefix="/v1", tags=["security"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/servers/{server_id}/security", response_model=ServerSecurity)
async def server_security(server_id: uuid.UUID, session: Session) -> ServerSecurity:
    await _require_server(session, server_id)
    data = await service.server_security(session, server_id, datetime.now(UTC))
    return ServerSecurity.model_validate(data)


@router.get("/security/events", response_model=SecurityEventPage)
async def security_events(
    session: Session,
    server_id: uuid.UUID | None = None,
    kind: Annotated[list[SecurityEventKind] | None, Query()] = None,
    source_ip: Annotated[str | None, Query(max_length=64)] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> SecurityEventPage:
    data = await service.list_events(
        session, server_id=server_id, kinds=kind, source_ip=source_ip, cursor=cursor, limit=limit
    )
    return SecurityEventPage.model_validate(data)


@router.get("/security/summary", response_model=FleetSecurity)
async def fleet_security(
    session: Session, hours: Annotated[int, Query(ge=1, le=168)] = 24
) -> FleetSecurity:
    return FleetSecurity.model_validate(
        await service.fleet_security(session, datetime.now(UTC), hours)
    )
