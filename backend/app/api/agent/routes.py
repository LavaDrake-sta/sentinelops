"""Endpoints called by agents (not by people).

Authenticated with the agent's bearer token, separately from user authentication:
an agent credential can only push data for its own server, nothing else.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import UnauthorizedError
from app.db.session import get_session
from app.models.server import Agent
from app.realtime.hub import Hub
from app.schemas.agent_api import (
    EnrollRequest,
    EnrollResponse,
    IngestResult,
    LogBatchIn,
    MetricsBatchIn,
)
from app.services.agents import authenticate_agent, enroll
from app.services.ingestion import ingest_logs, ingest_metrics

router = APIRouter(prefix="/agent/v1", tags=["agent"])

Session = Annotated[AsyncSession, Depends(get_session)]


async def current_agent(
    session: Session, authorization: Annotated[str | None, Header()] = None
) -> Agent:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError("Missing bearer token")
    return await authenticate_agent(session, token.strip())


CurrentAgent = Annotated[Agent, Depends(current_agent)]


def hub_of(request: Request) -> Hub:
    hub: Hub = request.app.state.hub
    return hub


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/enroll", response_model=EnrollResponse, status_code=status.HTTP_201_CREATED)
async def enroll_machine(body: EnrollRequest, request: Request, session: Session) -> EnrollResponse:
    """Exchange a group join token for a permanent, per-server agent token."""
    response = await enroll(session, body, client_ip(request))
    await hub_of(request).publish({"type": "fleet.changed"})
    return response


@router.post("/metrics", response_model=IngestResult, status_code=status.HTTP_202_ACCEPTED)
async def push_metrics(
    batch: MetricsBatchIn, agent: CurrentAgent, request: Request, session: Session
) -> IngestResult:
    outcome = await ingest_metrics(session, agent, batch, client_ip(request))
    hub = hub_of(request)
    await hub.publish({"type": "server.metrics", "server_id": str(outcome.server_id)})
    if outcome.status_changed:
        await hub.publish({"type": "fleet.changed"})
    return outcome.result


@router.post("/logs", response_model=IngestResult, status_code=status.HTTP_202_ACCEPTED)
async def push_logs(
    batch: LogBatchIn, agent: CurrentAgent, request: Request, session: Session
) -> IngestResult:
    server_id = str(agent.server_id)
    result = await ingest_logs(session, agent, batch)
    if result.accepted:
        await hub_of(request).publish({"type": "server.logs", "server_id": server_id})
    return result
