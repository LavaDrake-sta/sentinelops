"""Controlled recovery: admins decide what may run, operators run it, everyone sees it."""

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings
from app.auth.deps import Admin, Operator
from app.core.config import Settings
from app.db.session import get_session
from app.schemas.recovery import (
    RecoveryActionRead,
    RecoveryOverview,
    RecoveryRequest,
    RecoverySettingsUpdate,
)
from app.services import recovery as service

router = APIRouter(prefix="/v1", tags=["recovery"])

Session = Annotated[AsyncSession, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


async def _changed(request: Request, server_id: uuid.UUID) -> None:
    await request.app.state.hub.publish({"type": "server.recovery", "server_id": str(server_id)})


@router.get("/servers/{server_id}/recovery", response_model=RecoveryOverview)
async def get_recovery(server_id: uuid.UUID, session: Session) -> RecoveryOverview:
    return await service.get_overview(session, server_id)


@router.put("/servers/{server_id}/recovery", response_model=RecoveryOverview)
async def update_recovery(
    server_id: uuid.UUID,
    body: RecoverySettingsUpdate,
    session: Session,
    request: Request,
    user: Admin,
) -> RecoveryOverview:
    overview = await service.update_settings(session, server_id, body, user)
    await _changed(request, server_id)
    return overview


@router.post(
    "/servers/{server_id}/recovery/actions",
    response_model=RecoveryActionRead,
    status_code=status.HTTP_201_CREATED,
)
async def request_recovery_action(
    server_id: uuid.UUID,
    body: RecoveryRequest,
    session: Session,
    request: Request,
    settings: AppSettings,
    user: Operator,
) -> RecoveryActionRead:
    action = await service.request_action(
        session,
        server_id,
        body,
        user,
        ttl=timedelta(seconds=settings.recovery_queue_ttl_seconds),
    )
    await _changed(request, server_id)
    return action


@router.post("/recovery/actions/{action_id}/cancel", response_model=RecoveryActionRead)
async def cancel_recovery_action(
    action_id: uuid.UUID, session: Session, request: Request, user: Operator
) -> RecoveryActionRead:
    action = await service.cancel_action(session, action_id, user)
    await _changed(request, action.server_id)
    return action
