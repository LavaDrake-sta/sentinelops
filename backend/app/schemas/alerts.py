import uuid
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import (
    AlertKind,
    AlertMetric,
    AlertStatus,
    Comparison,
    DetectionMethod,
    Severity,
)
from app.schemas.common import ORMModel

_STATE_METRICS = (
    AlertMetric.HEARTBEAT,
    AlertMetric.SERVICE_DOWN,
    AlertMetric.PROCESS_DOWN,
    AlertMetric.NEW_LISTENING_PORT,
    AlertMetric.SENSITIVE_FILE_CHANGED,
)
_ANOMALY_METRICS = (AlertMetric.CPU_PERCENT, AlertMetric.MEMORY_PERCENT)


class AlertRead(ORMModel):
    id: uuid.UUID
    kind: AlertKind
    rule_id: uuid.UUID | None
    server_id: uuid.UUID | None
    server_name: str | None = None
    group_id: uuid.UUID | None
    group_name: str | None = None
    incident_id: uuid.UUID | None = None
    resource_key: str
    status: AlertStatus
    severity: Severity
    title: str
    details: dict[str, Any]
    trigger_value: float | None
    opened_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None


class _RuleFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, max_length=2000)
    comparison: Comparison | None = None
    threshold: float | None = None
    sensitivity: float | None = Field(default=None, gt=0, le=20)
    duration_seconds: int = Field(default=0, ge=0, le=86_400)
    cooldown_seconds: int = Field(default=300, ge=0, le=86_400)
    resource_filter: str | None = Field(default=None, max_length=512)
    enabled: bool = True


class AlertRuleCreate(_RuleFields):
    name: str = Field(min_length=1, max_length=200)
    metric: AlertMetric
    detection: DetectionMethod = DetectionMethod.THRESHOLD
    severity: Severity
    server_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        validate_rule(
            self.metric,
            self.detection,
            self.comparison,
            self.threshold,
            self.sensitivity,
            self.server_id,
            self.group_id,
        )
        return self


class AlertRuleUpdate(BaseModel):
    """Partial update; the merged rule is validated again by the service."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    severity: Severity | None = None
    comparison: Comparison | None = None
    threshold: float | None = None
    sensitivity: float | None = Field(default=None, gt=0, le=20)
    duration_seconds: int | None = Field(default=None, ge=0, le=86_400)
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86_400)
    resource_filter: str | None = Field(default=None, max_length=512)
    enabled: bool | None = None


class AlertRuleRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    metric: AlertMetric
    detection: DetectionMethod
    comparison: Comparison | None
    threshold: float | None
    sensitivity: float | None
    duration_seconds: int
    cooldown_seconds: int
    severity: Severity
    server_id: uuid.UUID | None
    group_id: uuid.UUID | None
    resource_filter: str | None
    enabled: bool
    active_alerts: int = 0


def validate_rule(
    metric: AlertMetric,
    detection: DetectionMethod,
    comparison: Comparison | None,
    threshold: float | None,
    sensitivity: float | None,
    server_id: uuid.UUID | None,
    group_id: uuid.UUID | None,
) -> None:
    """The same rules as the table's CHECK constraints, as readable 422 messages."""
    if server_id is not None and group_id is not None:
        raise ValueError("A rule applies to one server, one group, or all servers - not both")
    if detection is DetectionMethod.ANOMALY:
        if metric not in _ANOMALY_METRICS:
            raise ValueError("Anomaly detection works for cpu_percent and memory_percent")
        if sensitivity is None:
            raise ValueError("Anomaly rules need a sensitivity (e.g. 4)")
    elif metric not in _STATE_METRICS and (threshold is None or comparison is None):
        raise ValueError("Threshold rules need a comparison and a threshold")
