"""Agent credentials: per-server tokens, group join tokens, and self-enrollment."""

import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from app.core.security import (
    AGENT_TOKEN_PREFIX,
    JOIN_TOKEN_PREFIX,
    display_prefix,
    generate_token,
    hash_token,
)
from app.models.enums import ActorType, Environment
from app.models.server import Agent, EnrollmentToken, Server, ServerGroup
from app.models.user import User
from app.schemas.agent_api import EnrollRequest, EnrollResponse
from app.services.audit import record_audit

logger = logging.getLogger(__name__)

_NAME_UNSAFE = re.compile(r"[^a-z0-9._-]+")


@dataclass(frozen=True)
class IssuedToken:
    token: str  # plaintext: returned to the caller once, never stored
    token_prefix: str
    agent_id: uuid.UUID


async def issue_agent_token(
    session: AsyncSession, server_id: uuid.UUID, actor: User | None = None
) -> IssuedToken:
    """Create a new agent credential for a server, revoking the previous one.

    Revoke-then-insert runs in one transaction, so there is never a moment with two
    active agents (the partial unique index would reject it anyway).
    """
    server = await session.get(Server, server_id)
    if server is None:
        raise NotFoundError("Server not found")

    now = datetime.now(UTC)
    await session.execute(
        update(Agent)
        .where(Agent.server_id == server_id, Agent.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    token = generate_token(AGENT_TOKEN_PREFIX)
    agent = Agent(
        server_id=server_id, token_hash=hash_token(token), token_prefix=display_prefix(token)
    )
    session.add(agent)
    await session.flush()
    await record_audit(
        session,
        action="agent.token_issued",
        actor_type=ActorType.USER,
        actor=actor,
        resource_type="server",
        resource_id=str(server_id),
        details={"name": server.name, "token_prefix": agent.token_prefix},
    )
    await session.commit()
    return IssuedToken(token=token, token_prefix=agent.token_prefix, agent_id=agent.id)


async def authenticate_agent(session: AsyncSession, token: str) -> Agent:
    agent = await session.scalar(
        select(Agent).where(Agent.token_hash == hash_token(token), Agent.revoked_at.is_(None))
    )
    if agent is None:
        raise UnauthorizedError("Invalid or revoked agent token")
    return agent


# ---------------------------------------------------------------- join tokens


@dataclass(frozen=True)
class NewJoinToken:
    token: str
    record: EnrollmentToken


async def create_join_token(
    session: AsyncSession,
    *,
    group_id: uuid.UUID | None,
    environment: Environment,
    labels: dict[str, str],
    expires_in: timedelta,
    max_uses: int | None,
    description: str | None,
    actor: User | None = None,
) -> NewJoinToken:
    if group_id is not None and await session.get(ServerGroup, group_id) is None:
        raise NotFoundError("Server group not found")
    token = generate_token(JOIN_TOKEN_PREFIX)
    record = EnrollmentToken(
        token_hash=hash_token(token),
        token_prefix=display_prefix(token),
        group_id=group_id,
        environment=environment,
        labels=labels,
        expires_at=datetime.now(UTC) + expires_in,
        max_uses=max_uses,
        description=description,
    )
    session.add(record)
    await session.flush()
    await record_audit(
        session,
        action="enrollment_token.create",
        actor_type=ActorType.USER,
        actor=actor,
        resource_type="enrollment_token",
        resource_id=str(record.id),
        details={"group_id": str(group_id) if group_id else None, "max_uses": max_uses},
    )
    await session.commit()
    return NewJoinToken(token=token, record=record)


async def revoke_join_token(
    session: AsyncSession, token_id: uuid.UUID, actor: User | None = None
) -> None:
    record = await session.get(EnrollmentToken, token_id)
    if record is None:
        raise NotFoundError("Enrollment token not found")
    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        await record_audit(
            session,
            action="enrollment_token.revoke",
            actor_type=ActorType.USER,
            actor=actor,
            resource_type="enrollment_token",
            resource_id=str(token_id),
        )
        await session.commit()


def _server_name_from_hostname(hostname: str) -> str:
    name = _NAME_UNSAFE.sub("-", hostname.lower()).strip("-._")[:90]
    return name or "server"


async def enroll(session: AsyncSession, request: EnrollRequest, ip: str | None) -> EnrollResponse:
    """A new machine presents a join token and becomes a registered server.

    The use counter is incremented with a single conditional UPDATE ... RETURNING, so two
    machines racing for the last use of a token cannot both succeed.
    """
    now = datetime.now(UTC)
    claimed = await session.execute(
        update(EnrollmentToken)
        .where(
            EnrollmentToken.token_hash == hash_token(request.join_token),
            EnrollmentToken.revoked_at.is_(None),
            EnrollmentToken.expires_at > now,
            (EnrollmentToken.max_uses.is_(None))
            | (EnrollmentToken.use_count < EnrollmentToken.max_uses),
        )
        .values(use_count=EnrollmentToken.use_count + 1)
        .returning(EnrollmentToken)
    )
    join = claimed.scalar_one_or_none()
    if join is None:
        raise UnauthorizedError("Join token is invalid, expired, revoked or used up")

    existing = await session.scalar(
        select(Agent).where(Agent.machine_id == request.machine_id, Agent.revoked_at.is_(None))
    )
    if existing is not None:
        await session.rollback()  # do not consume a use for a refused enrollment
        raise ConflictError(
            "This machine is already enrolled. Revoke its agent before enrolling again."
        )

    base_name = _server_name_from_hostname(request.hostname)
    taken = await session.scalar(select(Server.id).where(Server.name == base_name))
    name = base_name if taken is None else f"{base_name}-{secrets.token_hex(2)}"

    labels: dict[str, Any] = dict(join.labels)
    server = Server(name=name, group_id=join.group_id, environment=join.environment, labels=labels)
    session.add(server)
    await session.flush()
    token = generate_token(AGENT_TOKEN_PREFIX)
    session.add(
        Agent(
            server_id=server.id,
            token_hash=hash_token(token),
            token_prefix=display_prefix(token),
            machine_id=request.machine_id,
            hostname=request.hostname,
            platform=request.platform,
            last_ip=ip,
        )
    )
    await record_audit(
        session,
        action="server.enrolled",
        actor_type=ActorType.AGENT,
        actor_label=request.hostname,
        resource_type="server",
        resource_id=str(server.id),
        ip=ip,
        details={"join_token_prefix": join.token_prefix, "machine_id": request.machine_id},
    )
    try:
        await session.commit()
    except IntegrityError as exc:  # lost a race with an identical enrollment
        await session.rollback()
        raise ConflictError("This machine is already enrolled") from exc
    logger.info("server_enrolled", extra={"server": name, "group_id": str(join.group_id)})
    return EnrollResponse(
        server_id=str(server.id),
        server_name=name,
        agent_token=token,
        environment=join.environment,
    )
