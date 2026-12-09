from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_ctx
from app.models.audit import AuditLog
from app.models.enums import ActorType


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
) -> None:
    """Add an audit row to the current transaction, so it commits (or rolls back)
    together with the change it describes. The user is attached in Phase 8."""
    session.add(
        AuditLog(
            action=action,
            actor_type=actor_type,
            actor_label=actor_label,
            resource_type=resource_type,
            resource_id=resource_id,
            success=success,
            ip=ip,
            request_id=request_id_ctx.get(),
            details=details or {},
        )
    )
