"""Endpoints called by agents (not by people).

Authenticated with the agent's bearer token, separately from user authentication:
an agent credential can only push data for its own server, nothing else.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import RateLimitedError, UnauthorizedError
from app.core.ratelimit import AgentLimits
from app.db.session import get_session
from app.models.server import Agent
from app.realtime.hub import Hub
from app.schemas.agent_api import (
    EnrollRequest,
    EnrollResponse,
    IngestResult,
    LogBatchIn,
    MetricsBatchIn,
    RecoveryClaimOut,
    RecoveryResultIn,
    SecurityEventBatchIn,
)
from app.services import recovery
from app.services.agents import authenticate_agent, enroll
from app.services.ingestion import ingest_logs, ingest_metrics
from app.services.security import ingest_security_events

logger = logging.getLogger(__name__)


def limits_of(request: Request) -> AgentLimits:
    limits: AgentLimits = request.app.state.agent_limits
    return limits


async def auth_failure_guard(request: Request) -> AsyncIterator[None]:
    """Refuse an IP that keeps presenting bad credentials, before touching the database.

    Every 401 from these endpoints (bad agent token, bad join token) costs that IP one
    attempt; when they run out the IP gets 429 until the window refills.
    """
    limits = limits_of(request)
    ip = client_ip(request) or "unknown"
    wait = limits.auth_failures.blocked_for(ip)
    if wait:
        raise RateLimitedError("Too many failed authentication attempts", retry_after=wait)
    try:
        yield
    except UnauthorizedError:
        limits.auth_failures.take(ip)
        logger.warning("agent_auth_failed", extra={"client_ip": ip, "path": request.url.path})
        raise


router = APIRouter(prefix="/agent/v1", tags=["agent"], dependencies=[Depends(auth_failure_guard)])

Session = Annotated[AsyncSession, Depends(get_session)]


async def current_agent(
    request: Request, session: Session, authorization: Annotated[str | None, Header()] = None
) -> Agent:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError("Missing bearer token")
    agent = await authenticate_agent(session, token.strip())
    wait = limits_of(request).per_agent.take(str(agent.id))
    if wait:
        raise RateLimitedError("This agent is sending too many requests", retry_after=wait)
    return agent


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
    if outcome.security_events:
        await hub.publish({"type": "server.security", "server_id": str(outcome.server_id)})
    return outcome.result


@router.post("/security-events", response_model=IngestResult, status_code=status.HTTP_202_ACCEPTED)
async def push_security_events(
    batch: SecurityEventBatchIn, agent: CurrentAgent, request: Request, session: Session
) -> IngestResult:
    """Logins and sudo read from the journal (agent >= 0.4)."""
    server_id = agent.server_id
    accepted, duplicates = await ingest_security_events(session, server_id, batch)
    await session.execute(
        update(Agent).where(Agent.id == agent.id).values(last_seen_at=datetime.now(UTC))
    )
    await session.commit()
    if accepted:
        await hub_of(request).publish({"type": "server.security", "server_id": str(server_id)})
    return IngestResult(accepted=accepted, duplicates=duplicates)


@router.post("/logs", response_model=IngestResult, status_code=status.HTTP_202_ACCEPTED)
async def push_logs(
    batch: LogBatchIn, agent: CurrentAgent, request: Request, session: Session
) -> IngestResult:
    server_id = str(agent.server_id)
    result = await ingest_logs(session, agent, batch)
    if result.accepted:
        await hub_of(request).publish({"type": "server.logs", "server_id": server_id})
    return result


@router.post("/recovery/claim", response_model=RecoveryClaimOut)
async def claim_recovery_actions(
    agent: CurrentAgent, request: Request, session: Session
) -> RecoveryClaimOut:
    """Agents with recovery turned on ask for work once per cycle (agent >= 0.5)."""
    claimed = await recovery.claim(session, agent)
    if claimed.commands:
        await hub_of(request).publish(
            {"type": "server.recovery", "server_id": str(agent.server_id)}
        )
    return claimed


@router.post("/recovery/{action_id}/result", status_code=status.HTTP_204_NO_CONTENT)
async def report_recovery_result(
    action_id: uuid.UUID,
    body: RecoveryResultIn,
    agent: CurrentAgent,
    request: Request,
    session: Session,
) -> None:
    outcome = await recovery.record_result(session, agent, action_id, body)
    if outcome.changed:
        await hub_of(request).publish(
            {"type": "server.recovery", "server_id": str(agent.server_id)}
        )
