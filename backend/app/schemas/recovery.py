"""Controlled recovery as the dashboard sees it."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import RecoveryStatus, UserRole
from app.schemas.agent_api import UnitName


class ActionTypeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    description: str
    min_role: UserRole
    requires_confirmation: bool


class RecoveryTarget(BaseModel):
    action_type: str = Field(max_length=64)
    target: UnitName


class AgentRecoveryOffer(BaseModel):
    """The agent's own (local) allowlist, as it reported it."""

    restart_service: list[str] = []
    health_check: list[str] = []


class RecoveryActionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    server_id: uuid.UUID
    action_type: str
    target: str
    status: RecoveryStatus
    requested_by_id: uuid.UUID | None
    requested_by: str | None = None  # email, filled in by the service
    alert_id: uuid.UUID | None
    requested_at: datetime
    expires_at: datetime
    dispatched_at: datetime | None
    completed_at: datetime | None
    exit_code: int | None
    output: str | None


class RecoveryOverview(BaseModel):
    server_id: uuid.UUID
    enabled: bool
    targets: list[RecoveryTarget]
    # None: no active agent, an agent older than 0.5, or recovery turned off on the host.
    agent_offers: AgentRecoveryOffer | None
    catalog: list[ActionTypeRead]
    actions: list[RecoveryActionRead]


class RecoverySettingsUpdate(BaseModel):
    enabled: bool
    targets: list[RecoveryTarget] = Field(default_factory=list, max_length=100)


class RecoveryRequest(BaseModel):
    action_type: str = Field(max_length=64)
    target: UnitName
    alert_id: uuid.UUID | None = None
    # Actions that change something must be confirmed explicitly by the person.
    confirm: bool = False
