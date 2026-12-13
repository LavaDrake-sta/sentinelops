"""The Agents page: every agent's reporting, scope and findings, problems first."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.fleet_agents import AgentDetail, AgentPage
from app.services import fleet_agents as service

router = APIRouter(prefix="/v1", tags=["agents"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/agents", response_model=AgentPage)
async def list_agents(
    session: Session,
    view: Annotated[
        service.View, Query(description="attention (default): only what needs a person")
    ] = "attention",
    q: Annotated[
        str | None, Query(max_length=100, description="server, host name, address or group")
    ] = None,
    group_id: uuid.UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AgentPage:
    return await service.list_agents(
        session, view=view, q=q, group_id=group_id, offset=offset, limit=limit
    )


@router.get("/agents/{server_id}", response_model=AgentDetail)
async def get_agent(server_id: uuid.UUID, session: Session) -> AgentDetail:
    return await service.agent_detail(session, server_id)
