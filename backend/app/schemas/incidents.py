import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import IncidentStatus, Severity
from app.schemas.common import ORMModel


class IncidentSummary(ORMModel):
    id: uuid.UUID
    alert_id: uuid.UUID | None
    server_id: uuid.UUID | None
    server_name: str
    severity: Severity
    title: str
    rule_name: str | None
    metric: str | None
    trigger_value: float | None
    threshold: float | None
    occurred_at: datetime
    status: IncidentStatus
    reviewed_at: datetime | None


class IncidentRead(IncidentSummary):
    snapshot_at: datetime | None
    context: dict[str, Any]
    logs: list[dict[str, Any]]
    logs_complete: bool
    review_note: str | None


class IncidentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(
        min_length=3,
        max_length=4000,
        description="What happened and what was done. Required: a review is a human decision.",
    )
