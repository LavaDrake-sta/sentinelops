"""Request/response schemas for servers and server groups."""

import re
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.models.enums import Environment, ServerStatus
from app.schemas.common import ORMModel

# Hostname-like: lowercase letters, digits, dot, dash, underscore. Starts alphanumeric.
ResourceName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9][a-z0-9._-]{0,99}$"),
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]

_LABEL_KEY = re.compile(r"^[a-z0-9]([a-z0-9_./-]{0,61}[a-z0-9])?$")
MAX_LABELS = 20
MAX_LABEL_VALUE = 128


def _validate_labels(labels: dict[str, str]) -> dict[str, str]:
    if len(labels) > MAX_LABELS:
        raise ValueError(f"at most {MAX_LABELS} labels")
    for key, value in labels.items():
        if not _LABEL_KEY.fullmatch(key):
            raise ValueError(f"invalid label key {key!r}: lowercase letters, digits, _ . / -")
        if len(value) > MAX_LABEL_VALUE:
            raise ValueError(f"label {key!r}: value longer than {MAX_LABEL_VALUE} characters")
    return labels


Labels = Annotated[dict[str, str], AfterValidator(_validate_labels)]


# ---------------------------------------------------------------- groups


class ServerGroupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ResourceName
    description: Description | None = None
    min_healthy_servers: int | None = Field(default=None, ge=1)


class ServerGroupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ResourceName | None = None
    description: Description | None = None
    min_healthy_servers: int | None = Field(default=None, ge=1)


class ServerGroupSummary(ORMModel):
    id: uuid.UUID
    name: str


class ServerGroupRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    min_healthy_servers: int | None
    server_count: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- servers


class ServerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ResourceName
    description: Description | None = None
    group_id: uuid.UUID | None = None
    environment: Environment = Environment.PRODUCTION
    labels: Labels = Field(default_factory=dict)


class ServerUpdate(BaseModel):
    """PATCH semantics: only fields present in the request are changed.
    Sending "group_id": null removes the server from its group."""

    model_config = ConfigDict(extra="forbid")

    name: ResourceName | None = None
    description: Description | None = None
    group_id: uuid.UUID | None = None
    environment: Environment | None = None
    labels: Labels | None = None


class AgentSummary(ORMModel):
    id: uuid.UUID
    token_prefix: str
    hostname: str | None
    agent_version: str | None
    platform: str | None
    platform_release: str | None
    last_seen_at: datetime | None


class ServerRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    group: ServerGroupSummary | None
    environment: Environment
    labels: dict[str, str]
    status: ServerStatus
    recovery_enabled: bool
    agent: AgentSummary | None
    created_at: datetime
    updated_at: datetime
