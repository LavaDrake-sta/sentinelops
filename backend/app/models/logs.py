"""Log lines shipped by agents: warnings and errors only (see ADR-0006).

`dedup_key` is computed by the agent (e.g. a hash of the journald cursor, or file path
+ byte offset), so a re-sent batch does not create duplicate lines:
UNIQUE (server_id, dedup_key).
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, str_enum
from app.models.enums import LogLevel, LogSource

MAX_MESSAGE_LENGTH = 8192


class LogEntry(Base):
    __tablename__ = "log_entries"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    server_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    source: Mapped[LogSource] = mapped_column(str_enum(LogSource, "log_source"))
    # journald: the systemd unit ("nginx.service"); file: the path; agent: the logger name
    source_name: Mapped[str] = mapped_column(String(512))
    level: Mapped[LogLevel] = mapped_column(str_enum(LogLevel, "log_level"))
    message: Mapped[str] = mapped_column(Text)
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    dedup_key: Mapped[str] = mapped_column(String(128))

    __table_args__ = (
        Index("uq_log_entries_server_dedup", "server_id", "dedup_key", unique=True),
        # "latest logs of this server", optionally filtered by level
        Index("ix_log_entries_server_time", "server_id", logged_at.desc()),
        Index("ix_log_entries_server_level_time", "server_id", "level", logged_at.desc()),
        # Full-text search box in the dashboard ('simple' = no language-specific stemming,
        # works for English and Hebrew messages alike).
        Index(
            "ix_log_entries_message_fts",
            text("to_tsvector('simple', message)"),
            postgresql_using="gin",
        ),
    )
