"""Controlled recovery: who may ask a server to do what, and what happened (docs/adr/0008).

An action runs only when four independent checks all agree:
1. the platform supports the action kind     (recovery_action_types, with a minimum role)
2. the server allows it on that target       (recovery_enabled + server_recovery_targets)
3. the agent on the host offered it          (agents.recovery_capabilities, its local list)
4. the agent checks its local list again just before running it

Delivery: the agent claims a queued action with FOR UPDATE SKIP LOCKED, which hands each
action out once. Execution is *at most once*: an action is never handed out twice, so a
lost result is reported as unknown, never retried behind anyone's back.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import RANK, ForbiddenError
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.models.alerts import Alert
from app.models.enums import ActorType, RecoveryStatus, ServerStatus
from app.models.recovery import RecoveryAction, RecoveryActionType, ServerRecoveryTarget
from app.models.server import Agent, Server
from app.models.user import User
from app.schemas.agent_api import RecoveryClaimOut, RecoveryCommandOut, RecoveryResultIn
from app.schemas.recovery import (
    ActionTypeRead,
    AgentRecoveryOffer,
    RecoveryActionRead,
    RecoveryOverview,
    RecoveryRequest,
    RecoverySettingsUpdate,
    RecoveryTarget,
)
from app.services.audit import record_audit

HISTORY_LIMIT = 50
OFFLINE_STATUSES = (ServerStatus.OFFLINE, ServerStatus.PENDING)
OPEN_STATUSES = (RecoveryStatus.QUEUED, RecoveryStatus.DISPATCHED)
# Claim the oldest waiting actions of one server. FOR UPDATE SKIP LOCKED: two concurrent
# claims never see the same row, and neither waits for the other.
CLAIM_SQL = text(
    """
    UPDATE recovery_actions SET status = 'dispatched', dispatched_at = now()
    WHERE id IN (
        SELECT id FROM recovery_actions
        WHERE server_id = :server_id AND status = 'queued' AND expires_at > now()
        ORDER BY requested_at
        LIMIT :limit
        FOR UPDATE SKIP LOCKED
    )
    RETURNING id, action_type, target, expires_at
    """
)
NOT_PICKED_UP = "Not picked up by the agent before it expired."
NO_RESULT = (
    "The agent took this action but sent no result in time. It may or may not have run; "
    "check the server before trying again."
)


async def _server(session: AsyncSession, server_id: uuid.UUID) -> Server:
    server = await session.get(Server, server_id)
    if server is None:
        raise NotFoundError("Server not found")
    return server


async def _active_agent(session: AsyncSession, server_id: uuid.UUID) -> Agent | None:
    agent: Agent | None = await session.scalar(
        select(Agent).where(Agent.server_id == server_id, Agent.revoked_at.is_(None))
    )
    return agent


def _offers(agent: Agent | None) -> AgentRecoveryOffer | None:
    if agent is None or agent.recovery_capabilities is None:
        return None
    return AgentRecoveryOffer.model_validate(agent.recovery_capabilities)


async def _catalog(session: AsyncSession) -> dict[str, RecoveryActionType]:
    rows = await session.scalars(select(RecoveryActionType).order_by(RecoveryActionType.key))
    return {row.key: row for row in rows.all()}


async def _history(session: AsyncSession, server_id: uuid.UUID) -> list[RecoveryActionRead]:
    rows = await session.execute(
        select(RecoveryAction, User.email)
        .outerjoin(User, User.id == RecoveryAction.requested_by_id)
        .where(RecoveryAction.server_id == server_id)
        .order_by(RecoveryAction.requested_at.desc(), RecoveryAction.id)
        .limit(HISTORY_LIMIT)
    )
    return [
        RecoveryActionRead.model_validate(action).model_copy(update={"requested_by": email})
        for action, email in rows.all()
    ]


async def get_overview(session: AsyncSession, server_id: uuid.UUID) -> RecoveryOverview:
    server = await _server(session, server_id)
    targets = await session.scalars(
        select(ServerRecoveryTarget)
        .where(ServerRecoveryTarget.server_id == server_id)
        .order_by(ServerRecoveryTarget.action_type, ServerRecoveryTarget.target)
    )
    catalog = await _catalog(session)
    return RecoveryOverview(
        server_id=server.id,
        enabled=server.recovery_enabled,
        targets=[RecoveryTarget(action_type=t.action_type, target=t.target) for t in targets],
        agent_offers=_offers(await _active_agent(session, server_id)),
        catalog=[ActionTypeRead.model_validate(c) for c in catalog.values()],
        actions=await _history(session, server_id),
    )


async def update_settings(
    session: AsyncSession, server_id: uuid.UUID, body: RecoverySettingsUpdate, actor: User
) -> RecoveryOverview:
    """Replace the server's allowlist (admins). Open actions on removed targets are cancelled."""
    server = await _server(session, server_id)
    catalog = await _catalog(session)
    wanted = {(t.action_type, t.target) for t in body.targets}
    unknown = sorted({a for a, _ in wanted} - catalog.keys())
    if unknown:
        raise BadRequestError(f"Unknown action type: {', '.join(unknown)}")

    server.recovery_enabled = body.enabled
    await session.execute(
        delete(ServerRecoveryTarget).where(ServerRecoveryTarget.server_id == server_id)
    )
    session.add_all(
        ServerRecoveryTarget(server_id=server_id, action_type=a, target=t) for a, t in wanted
    )
    # Anything still waiting that is no longer allowed must not run later.
    open_actions = await session.scalars(
        select(RecoveryAction).where(
            RecoveryAction.server_id == server_id,
            RecoveryAction.status == RecoveryStatus.QUEUED,
        )
    )
    now = datetime.now(UTC)
    for action in open_actions.all():
        if not body.enabled or (action.action_type, action.target) not in wanted:
            action.status = RecoveryStatus.CANCELLED
            action.completed_at = now
            action.output = "Cancelled: no longer allowed on this server."
    await record_audit(
        session,
        action="recovery.settings_update",
        actor_type=ActorType.USER,
        actor=actor,
        resource_type="server",
        resource_id=str(server_id),
        details={
            "name": server.name,
            "enabled": body.enabled,
            "targets": sorted(f"{a}:{t}" for a, t in wanted),
        },
    )
    await session.commit()
    return await get_overview(session, server_id)


async def request_action(
    session: AsyncSession,
    server_id: uuid.UUID,
    body: RecoveryRequest,
    actor: User,
    *,
    ttl: timedelta,
) -> RecoveryActionRead:
    server = await _server(session, server_id)
    kind = (await _catalog(session)).get(body.action_type)
    if kind is None:
        raise BadRequestError(f"Unknown action type: {body.action_type}")
    if RANK[actor.role] < RANK[kind.min_role]:
        raise ForbiddenError(f"This action needs the {kind.min_role.value} role")
    if kind.requires_confirmation and not body.confirm:
        raise BadRequestError("This action changes the server: confirm it first")

    if not server.recovery_enabled:
        raise ConflictError(f"Recovery actions are turned off for {server.name}")
    allowed = await session.get(ServerRecoveryTarget, (server_id, body.action_type, body.target))
    if allowed is None:
        raise ConflictError(f"{body.action_type} on {body.target} is not allowed on {server.name}")
    agent = await _active_agent(session, server_id)
    offers = _offers(agent)
    if offers is None:
        raise ConflictError(
            f"The agent on {server.name} does not offer recovery actions "
            "(agent 0.5 or newer, with recovery turned on in its configuration)"
        )
    if body.target not in getattr(offers, body.action_type, []):
        raise ConflictError(
            f"The agent on {server.name} does not allow {body.action_type} on {body.target} "
            "(its local allowlist)"
        )
    if server.status in OFFLINE_STATUSES:
        raise ConflictError(f"{server.name} is {server.status.value}: the action could not run")
    if body.alert_id is not None:
        alert = await session.get(Alert, body.alert_id)
        if alert is None or alert.server_id != server_id:
            raise BadRequestError("That alert does not belong to this server")

    now = datetime.now(UTC)
    action = RecoveryAction(
        server_id=server_id,
        action_type=body.action_type,
        target=body.target,
        status=RecoveryStatus.QUEUED,
        requested_by_id=actor.id,
        alert_id=body.alert_id,
        requested_at=now,
        expires_at=now + ttl,
    )
    server_name = server.name  # the rollback below expires every loaded object
    session.add(action)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(
            f"{body.action_type} on {body.target} is already waiting or running on {server_name}"
        ) from exc
    await record_audit(
        session,
        action="recovery.request",
        actor_type=ActorType.USER,
        actor=actor,
        resource_type="recovery_action",
        resource_id=str(action.id),
        details={
            "name": f"{body.target} on {server_name}",
            "action_type": body.action_type,
            "target": body.target,
        },
    )
    await session.commit()
    await session.refresh(action)
    return RecoveryActionRead.model_validate(action).model_copy(
        update={"requested_by": actor.email}
    )


async def cancel_action(
    session: AsyncSession, action_id: uuid.UUID, actor: User
) -> RecoveryActionRead:
    """Only a queued action can be cancelled: once the agent has it, it may be running."""
    result = await session.execute(
        update(RecoveryAction)
        .where(RecoveryAction.id == action_id, RecoveryAction.status == RecoveryStatus.QUEUED)
        .values(
            status=RecoveryStatus.CANCELLED,
            completed_at=datetime.now(UTC),
            output=f"Cancelled by {actor.email}.",
        )
        .returning(RecoveryAction)
    )
    action = result.scalar_one_or_none()
    if action is None:
        existing = await session.get(RecoveryAction, action_id)
        if existing is None:
            raise NotFoundError("Recovery action not found")
        raise ConflictError(
            f"Only a waiting action can be cancelled (this one is {existing.status.value})"
        )
    await record_audit(
        session,
        action="recovery.cancel",
        actor_type=ActorType.USER,
        actor=actor,
        resource_type="recovery_action",
        resource_id=str(action_id),
        details={
            "name": action.target,
            "action_type": action.action_type,
            "target": action.target,
        },
    )
    await session.commit()
    return RecoveryActionRead.model_validate(action)


# ------------------------------------------------------------------ agent side


async def claim(session: AsyncSession, agent: Agent, limit: int = 1) -> RecoveryClaimOut:
    """Hand the agent its oldest waiting actions, each exactly once (see CLAIM_SQL)."""
    rows = await session.execute(
        CLAIM_SQL,
        {"server_id": agent.server_id, "limit": limit},
    )
    server_name = await session.scalar(select(Server.name).where(Server.id == agent.server_id))
    commands = [
        RecoveryCommandOut(
            id=r.id, action_type=r.action_type, target=r.target, expires_at=r.expires_at
        )
        for r in rows.all()
    ]
    for command in commands:
        await record_audit(
            session,
            action="recovery.dispatched",
            actor_type=ActorType.AGENT,
            actor_label=f"agent {agent.token_prefix}",
            resource_type="recovery_action",
            resource_id=str(command.id),
            details={
                "name": f"{command.target} on {server_name}",
                "action_type": command.action_type,
                "target": command.target,
            },
        )
    await session.commit()
    return RecoveryClaimOut(commands=commands)


@dataclass(frozen=True)
class ResultOutcome:
    action: RecoveryAction
    changed: bool


async def record_result(
    session: AsyncSession, agent: Agent, action_id: uuid.UUID, body: RecoveryResultIn
) -> ResultOutcome:
    """Store what the agent reports. Re-sending the same result is harmless (the agent
    retries when the response is lost). A result that arrives after the action was
    marked "no result" still wins: it is the truth about what ran."""
    action = await session.get(RecoveryAction, action_id, with_for_update=True)
    if action is None or action.server_id != agent.server_id:
        # Same answer for "missing" and "someone else's": no probing other servers' actions.
        raise NotFoundError("Recovery action not found")
    late = action.status is RecoveryStatus.EXPIRED and action.dispatched_at is not None
    if action.status is not RecoveryStatus.DISPATCHED and not late:
        if action.status in (RecoveryStatus.SUCCEEDED, RecoveryStatus.FAILED):
            return ResultOutcome(action, changed=False)
        raise ConflictError(f"This action was never handed out (it is {action.status.value})")

    server_name = await session.scalar(select(Server.name).where(Server.id == agent.server_id))
    action.status = RecoveryStatus.SUCCEEDED if body.succeeded else RecoveryStatus.FAILED
    action.exit_code = body.exit_code
    action.output = body.output
    action.completed_at = body.finished_at
    await record_audit(
        session,
        action=f"recovery.{action.status.value}",
        actor_type=ActorType.AGENT,
        actor_label=f"agent {agent.token_prefix}",
        resource_type="recovery_action",
        resource_id=str(action.id),
        success=body.succeeded,
        details={
            "name": f"{action.target} on {server_name}",
            "action_type": action.action_type,
            "target": action.target,
            "exit_code": body.exit_code,
            "late": late,
        },
    )
    await session.commit()
    return ResultOutcome(action, changed=True)


async def expire_actions(
    session: AsyncSession, *, result_deadline: timedelta, now: datetime | None = None
) -> list[uuid.UUID]:
    """Close what can no longer happen. Returns the affected servers."""
    now = now or datetime.now(UTC)
    never_taken = await session.execute(
        update(RecoveryAction)
        .where(RecoveryAction.status == RecoveryStatus.QUEUED, RecoveryAction.expires_at <= now)
        .values(status=RecoveryStatus.EXPIRED, completed_at=now, output=NOT_PICKED_UP)
        .returning(RecoveryAction.id, RecoveryAction.server_id, RecoveryAction.target)
    )
    no_result = await session.execute(
        update(RecoveryAction)
        .where(
            RecoveryAction.status == RecoveryStatus.DISPATCHED,
            RecoveryAction.dispatched_at <= now - result_deadline,
        )
        .values(status=RecoveryStatus.EXPIRED, completed_at=now, output=NO_RESULT)
        .returning(RecoveryAction.id, RecoveryAction.server_id, RecoveryAction.target)
    )
    servers: set[uuid.UUID] = set()
    for rows, reason in ((never_taken.all(), "not_picked_up"), (no_result.all(), "no_result")):
        for action_id, server_id, target in rows:
            servers.add(server_id)
            await record_audit(
                session,
                action="recovery.expired",
                actor_type=ActorType.SYSTEM,
                resource_type="recovery_action",
                resource_id=str(action_id),
                success=False,
                details={"name": target, "reason": reason},
            )
    await session.commit()
    return sorted(servers)
