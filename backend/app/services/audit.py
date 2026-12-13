"""The audit trail: who did what, from where, and whether it worked.

Rows are append-only (a database trigger refuses UPDATE and DELETE), so the trail
cannot be quietly edited after the fact - including by an admin.
"""

from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import client_ip_ctx, request_id_ctx
from app.models.audit import AuditLog
from app.models.enums import ActorType
from app.models.user import User


def record(
    session: AsyncSession,
    request: Request | None,
    actor: User | None,
    action: str,
    *,
    resource_type: str | None = None,
    resource_id: object | None = None,
    success: bool = True,
    details: dict[str, Any] | None = None,
    actor_label: str | None = None,
) -> None:
    """Adds the row to the caller's transaction: it commits with the change it describes."""
    # Prefer the identity captured at authentication: `actor` may be expired by a commit.
    known = getattr(request.state, "actor", None) if request is not None else None
    user_id = known.id if known else (actor.id if actor else None)
    label = known.email if known else (actor.email if actor else actor_label)
    session.add(
        AuditLog(
            actor_type=ActorType.USER if user_id or label else ActorType.SYSTEM,
            actor_user_id=user_id,
            actor_label=label,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            success=success,
            ip=_client_ip(request),
            request_id=request_id_ctx.get(),
            details=details or {},
        )
    )


def _client_ip(request: Request | None) -> str | None:
    if request is None or request.client is None:
        return None
    return request.client.host


async def log(
    session: AsyncSession,
    request: Request,
    actor: User,
    action: str,
    *,
    resource_type: str | None = None,
    resource_id: object | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Record a completed action and commit it (for routes whose service already committed)."""
    record(
        session,
        request,
        actor,
        action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
    )
    await session.commit()


async def record_audit(
    session: AsyncSession,
    *,
    action: str,
    actor_type: ActorType,
    resource_type: str | None = None,
    resource_id: str | None = None,
    success: bool = True,
    actor_label: str | None = None,
    ip: str | None = None,
    details: dict[str, Any] | None = None,
    actor: User | None = None,
) -> None:
    """Audit from service code (agents enrolling, tokens issued; `actor` when a user did it).
    Adds the row to the current transaction, so it commits or rolls back with the change."""
    session.add(
        AuditLog(
            action=action,
            actor_type=actor_type,
            actor_user_id=actor.id if actor else None,
            actor_label=actor.email if actor else actor_label,
            resource_type=resource_type,
            resource_id=resource_id,
            success=success,
            ip=ip or client_ip_ctx.get(),
            request_id=request_id_ctx.get(),
            details=details or {},
        )
    )
