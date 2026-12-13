import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.models.enums import SecurityEventKind


class SecurityEventRead(BaseModel):
    id: int
    server_id: uuid.UUID
    server_name: str | None = None
    occurred_at: datetime
    kind: SecurityEventKind
    user_name: str | None
    source_ip: str | None
    resource: str | None
    message: str
    detail: dict[str, Any]


class SecurityEventPage(BaseModel):
    items: list[SecurityEventRead]
    next_cursor: str | None


class SourceAddress(BaseModel):
    """An address that failed to log in."""

    source_ip: str
    failures: int
    servers: int
    users_tried: list[str]
    last_seen: datetime


class ServerSecurity(BaseModel):
    collected_at: datetime | None
    baseline_at: datetime | None
    sessions: list[dict[str, Any]]
    listening: list[dict[str, Any]]
    files: list[dict[str, Any]]
    # Ports and files that changed in the last 24 hours, to mark them in the tables.
    recent_ports: list[str]
    recent_files: list[str]
    failed_logins_24h: int
    top_sources: list[SourceAddress]


class FleetSecurity(BaseModel):
    window_hours: int
    counts: dict[str, int]
    top_sources: list[SourceAddress]
    sessions: list[dict[str, Any]]
