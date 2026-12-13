"""Host security: the latest state per server and the events derived from it.

`server_security_state` holds the most recent sessions / listening sockets / watched
files of each server. Every new state is compared with it, and what changed becomes a
`security_events` row (a new port, a changed authorized_keys, a login). Authentication
events read from the journal by the agent land in the same table.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, String, Text, text
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, str_enum
from app.models.enums import SecurityEventKind


class ServerSecurityState(Base):
    __tablename__ = "server_security_state"

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), primary_key=True
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sessions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    listening: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    files: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # First state seen: the baseline. Nothing before it counts as "new".
    baseline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SecurityEvent(Base):
    __tablename__ = "security_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    server_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[SecurityEventKind] = mapped_column(
        str_enum(SecurityEventKind, "security_event_kind")
    )
    user_name: Mapped[str | None] = mapped_column(String(255))
    source_ip: Mapped[str | None] = mapped_column(INET)
    # Port ("tcp/4444") or path, for the state-derived events.
    resource: Mapped[str | None] = mapped_column(String(1024))
    message: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    dedup_key: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        # Idempotent retries, like logs.
        Index("uq_security_events_server_dedup", "server_id", "dedup_key", unique=True),
        Index("ix_security_events_server_time", "server_id", occurred_at.desc()),
        Index("ix_security_events_kind_time", "kind", occurred_at.desc()),
        Index(
            "ix_security_events_ip_time",
            "source_ip",
            occurred_at.desc(),
            postgresql_where=text("source_ip IS NOT NULL"),
        ),
    )
