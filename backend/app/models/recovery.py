"""Controlled recovery (Phase 9): what may run, where, and what did run.

Three layers of allowlisting:
1. recovery_action_types      - the catalog of action *kinds* the platform supports
2. server_recovery_targets    - per server: which action may run on which target
                                (e.g. restart_service on nginx.service)
3. the agent's local allowlist - checked again on the server itself
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAt, UUIDPrimaryKey, str_enum
from app.models.enums import RecoveryStatus, UserRole


class RecoveryActionType(Base):
    __tablename__ = "recovery_action_types"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # "restart_service"
    description: Mapped[str] = mapped_column(Text)
    min_role: Mapped[UserRole] = mapped_column(str_enum(UserRole, "user_role"))
    requires_confirmation: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )


class ServerRecoveryTarget(CreatedAt, Base):
    __tablename__ = "server_recovery_targets"

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), primary_key=True
    )
    action_type: Mapped[str] = mapped_column(
        ForeignKey("recovery_action_types.key", ondelete="CASCADE"), primary_key=True
    )
    target: Mapped[str] = mapped_column(String(255), primary_key=True)


class RecoveryAction(UUIDPrimaryKey, Base):
    __tablename__ = "recovery_actions"

    server_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    action_type: Mapped[str] = mapped_column(ForeignKey("recovery_action_types.key"))
    target: Mapped[str] = mapped_column(String(255))
    status: Mapped[RecoveryStatus] = mapped_column(
        str_enum(RecoveryStatus, "recovery_status"),
        default=RecoveryStatus.QUEUED,
        server_default=RecoveryStatus.QUEUED,
    )
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id", ondelete="SET NULL"))
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_code: Mapped[int | None] = mapped_column(Integer)
    output: Mapped[str | None] = mapped_column(Text)  # truncated stdout/stderr

    __table_args__ = (
        # The agent's poll: "queued commands for my server" - kept tiny by the WHERE.
        Index(
            "ix_recovery_actions_queued",
            "server_id",
            "requested_at",
            postgresql_where=text("status = 'queued'"),
        ),
        Index("ix_recovery_actions_server_requested", "server_id", requested_at.desc()),
        # One open (queued or running) action per target: a double click cannot queue two.
        Index(
            "uq_recovery_actions_open",
            "server_id",
            "action_type",
            "target",
            unique=True,
            postgresql_where=text("status IN ('queued', 'dispatched')"),
        ),
        CheckConstraint("expires_at > requested_at", name="expires_after_request"),
    )
