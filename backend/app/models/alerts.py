"""Alert rules and the alerts they raise.

Deduplication is enforced by the database: `dedup_key` identifies "the same problem"
(rule or system check + server + resource, e.g. a mountpoint), and a partial unique
index allows at most one *unresolved* alert per key. Two evaluator runs racing each
other cannot open the same alert twice - the second INSERT simply fails.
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
    Integer,
    String,
    Text,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UUIDPrimaryKey, str_enum
from app.models.enums import (
    AlertKind,
    AlertMetric,
    AlertStatus,
    Comparison,
    DetectionMethod,
    Severity,
)


class AlertRule(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "alert_rules"

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    metric: Mapped[AlertMetric] = mapped_column(str_enum(AlertMetric, "alert_metric"))
    detection: Mapped[DetectionMethod] = mapped_column(
        str_enum(DetectionMethod, "detection_method"),
        default=DetectionMethod.THRESHOLD,
        server_default=DetectionMethod.THRESHOLD,
    )
    comparison: Mapped[Comparison | None] = mapped_column(str_enum(Comparison, "comparison"))
    threshold: Mapped[float | None] = mapped_column(Float)
    # Anomaly detection: how many standard deviations from this server's baseline.
    sensitivity: Mapped[float | None] = mapped_column(Float)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    severity: Mapped[Severity] = mapped_column(str_enum(Severity, "severity"))
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=300, server_default=text("300"))
    # Scope: one server, a whole group, or (both NULL) every server.
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("server_groups.id", ondelete="CASCADE"), index=True
    )
    # Narrows a rule to one resource: a mountpoint, a service or a process name.
    resource_filter: Mapped[str | None] = mapped_column(String(512))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint(
            "NOT (server_id IS NOT NULL AND group_id IS NOT NULL)", name="single_scope"
        ),
        CheckConstraint("duration_seconds >= 0", name="duration_non_negative"),
        CheckConstraint("cooldown_seconds >= 0", name="cooldown_non_negative"),
        CheckConstraint(
            "detection <> 'threshold' OR metric IN ('heartbeat', 'service_down', 'process_down',"
            " 'new_listening_port', 'sensitive_file_changed')"
            " OR (threshold IS NOT NULL AND comparison IS NOT NULL)",
            name="threshold_rule_complete",
        ),
        CheckConstraint(
            "detection <> 'anomaly' OR (sensitivity IS NOT NULL AND sensitivity > 0)",
            name="anomaly_rule_complete",
        ),
    )


class Alert(UUIDPrimaryKey, Base):
    __tablename__ = "alerts"

    kind: Mapped[AlertKind] = mapped_column(
        str_enum(AlertKind, "alert_kind"), default=AlertKind.RULE, server_default=AlertKind.RULE
    )
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alert_rules.id", ondelete="SET NULL")
    )
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE")
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("server_groups.id", ondelete="CASCADE")
    )
    resource_key: Mapped[str] = mapped_column(String(512), default="", server_default="")
    dedup_key: Mapped[str] = mapped_column(String(700))
    status: Mapped[AlertStatus] = mapped_column(
        str_enum(AlertStatus, "alert_status"),
        default=AlertStatus.OPEN,
        server_default=AlertStatus.OPEN,
    )
    severity: Mapped[Severity] = mapped_column(str_enum(Severity, "severity"))
    title: Mapped[str] = mapped_column(String(300))
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    trigger_value: Mapped[float | None] = mapped_column(Float)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL with resolved_at set = resolved automatically when the condition cleared.
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        Index(
            "uq_alerts_active_dedup",
            "dedup_key",
            unique=True,
            postgresql_where=text("status <> 'resolved'"),
        ),
        Index("ix_alerts_status_opened", "status", opened_at.desc()),
        Index("ix_alerts_server_opened", "server_id", opened_at.desc()),
        CheckConstraint(
            "kind <> 'rule' OR rule_id IS NOT NULL OR status = 'resolved'",
            name="rule_alert_has_rule",
        ),
        CheckConstraint(
            "status <> 'resolved' OR resolved_at IS NOT NULL", name="resolved_has_timestamp"
        ),
        CheckConstraint(
            "status = 'open' OR acknowledged_at IS NOT NULL OR resolved_at IS NOT NULL",
            name="lifecycle_timestamps",
        ),
    )
