"""Servers, how they are grouped, and the agents that report for them."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, str_enum
from app.models.enums import Environment, ServerStatus


class ServerGroup(UUIDPrimaryKey, Timestamps, Base):
    """Servers that run the same application, e.g. three web nodes behind a load balancer."""

    __tablename__ = "server_groups"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    # Group-level health: "critical if fewer than N servers are healthy" (Phase 7).
    min_healthy_servers: Mapped[int | None] = mapped_column(Integer)

    servers: Mapped[list["Server"]] = relationship(back_populates="group")

    __table_args__ = (
        CheckConstraint(
            "min_healthy_servers IS NULL OR min_healthy_servers >= 1", name="min_healthy"
        ),
    )


class Server(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "servers"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("server_groups.id", ondelete="SET NULL"), index=True
    )
    environment: Mapped[Environment] = mapped_column(
        str_enum(Environment, "environment"),
        default=Environment.PRODUCTION,
        server_default=Environment.PRODUCTION,
    )
    # Free-form key/value labels, e.g. {"role": "web", "region": "il"}. GIN-indexed for
    # containment queries: WHERE labels @> '{"role": "web"}'.
    labels: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[ServerStatus] = mapped_column(
        str_enum(ServerStatus, "server_status"),
        default=ServerStatus.PENDING,
        server_default=ServerStatus.PENDING,
    )
    # Recovery actions are off by default and must be enabled per server (Phase 9).
    recovery_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    group: Mapped[ServerGroup | None] = relationship(back_populates="servers")
    # The database cascades the delete (ondelete=CASCADE); without this the ORM would try
    # to set agents.server_id to NULL first and violate NOT NULL.
    agents: Mapped[list["Agent"]] = relationship(
        back_populates="server", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        Index("ix_servers_labels", labels, postgresql_using="gin"),
        Index("ix_servers_status", "status"),
    )


class Agent(UUIDPrimaryKey, CreatedAt, Base):
    """The credential and identity of the agent that reports for one server.

    Rules enforced by the database, not just by application code:
    - one *active* agent per server   (partial unique index on server_id)
    - one *active* agent per machine  (partial unique index on machine_id)
    A rotated or revoked agent keeps its row (revoked_at set) for the audit trail.
    """

    __tablename__ = "agents"

    server_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    # Only a SHA-256 of the token is stored. The token itself is shown once at creation.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_prefix: Mapped[str] = mapped_column(String(16))  # e.g. "sk_agent_7f3a" for display
    # Stable machine identity reported by the agent (/etc/machine-id, Windows MachineGuid).
    # Set on first contact; a different value with the same token = duplicated agent.
    machine_id: Mapped[str | None] = mapped_column(String(128))
    hostname: Mapped[str | None] = mapped_column(String(255))
    agent_version: Mapped[str | None] = mapped_column(String(32))
    platform: Mapped[str | None] = mapped_column(String(64))
    platform_release: Mapped[str | None] = mapped_column(String(128))
    boot_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ip: Mapped[str | None] = mapped_column(INET)
    # What the agent's local allowlist permits, as the agent reports it (agent >= 0.5):
    # {"restart_service": ["nginx.service"], "health_check": [...]}. NULL = not offered.
    recovery_capabilities: Mapped[dict[str, list[str]] | None] = mapped_column(JSONB)
    # What the agent watches and how its delivery is going, as of its last batch (>= 0.6).
    scope: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    delivery: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    server: Mapped[Server] = relationship(back_populates="agents")

    __table_args__ = (
        Index(
            "uq_agents_active_server",
            "server_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index(
            "uq_agents_active_machine",
            "machine_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL AND machine_id IS NOT NULL"),
        ),
        Index("ix_agents_last_seen_at", "last_seen_at"),
    )


class EnrollmentToken(UUIDPrimaryKey, CreatedAt, Base):
    """A join token: any machine presenting it can register itself as a new server
    in the given group (auto-scaling, cloud-init). Limited by expiry and use count."""

    __tablename__ = "enrollment_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_prefix: Mapped[str] = mapped_column(String(16))
    description: Mapped[str | None] = mapped_column(Text)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("server_groups.id", ondelete="CASCADE")
    )
    environment: Mapped[Environment] = mapped_column(
        str_enum(Environment, "environment"),
        default=Environment.PRODUCTION,
        server_default=Environment.PRODUCTION,
    )
    labels: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int | None] = mapped_column(Integer)
    use_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("max_uses IS NULL OR max_uses >= 1", name="max_uses_positive"),
        CheckConstraint("max_uses IS NULL OR use_count <= max_uses", name="use_count_within_limit"),
    )
