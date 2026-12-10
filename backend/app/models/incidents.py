"""Incidents: the pinned record of "something abnormal happened here, look at why".

Every alert that opens on a server pins one incident with a copy of the server's state
at that moment - load per component, the heaviest processes, services, the log lines
around it. It is a copy on purpose: metrics and logs expire after days, the incident
stays until a person has reviewed it. A database trigger refuses to delete an incident
that nobody reviewed, whatever code path tries.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKey, str_enum
from app.models.enums import IncidentStatus, Severity


class Incident(UUIDPrimaryKey, Base):
    __tablename__ = "incidents"

    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alerts.id", ondelete="SET NULL"), unique=True
    )
    # SET NULL, not CASCADE: deleting a server must not destroy evidence about it.
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("servers.id", ondelete="SET NULL")
    )
    server_name: Mapped[str] = mapped_column(String(100))
    severity: Mapped[Severity] = mapped_column(str_enum(Severity, "severity"))
    title: Mapped[str] = mapped_column(String(300))
    rule_name: Mapped[str | None] = mapped_column(String(200))
    metric: Mapped[str | None] = mapped_column(String(32))
    trigger_value: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[float | None] = mapped_column(Float)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Time of the snapshot the context was copied from (the last one at or before).
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    logs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # Logs arrive a little after metrics: a later pass adds the lines just after the event.
    logs_complete: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    status: Mapped[IncidentStatus] = mapped_column(
        str_enum(IncidentStatus, "incident_status"),
        default=IncidentStatus.PENDING_REVIEW,
        server_default=IncidentStatus.PENDING_REVIEW,
    )
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_incidents_status_occurred", "status", occurred_at.desc()),
        Index("ix_incidents_server_occurred", "server_id", occurred_at.desc()),
        CheckConstraint(
            "status <> 'reviewed' OR (reviewed_at IS NOT NULL AND review_note IS NOT NULL)",
            name="reviewed_has_note",
        ),
    )
