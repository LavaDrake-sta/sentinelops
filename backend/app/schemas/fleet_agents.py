"""The Agents page: one row per server, problems first, and one agent in depth."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.models.enums import Environment, ServerStatus
from app.schemas.alerts import AlertRead
from app.schemas.incidents import IncidentSummary
from app.schemas.security import SecurityEventRead

Level = Literal["critical", "warning", "info"]


class Issue(BaseModel):
    """One thing worth a look, in a sentence. `kind` lets the UI group and filter."""

    kind: Literal[
        "no_agent",
        "not_reporting",
        "late_reports",
        "data_lost",
        "backlog",
        "collector_errors",
        "outdated",
        "alerts",
        "security",
        "incidents",
    ]
    level: Level
    text: str


class Reporting(BaseModel):
    """Reports received in the last window, against what the interval promises."""

    window_minutes: int
    received: int
    expected: int | None  # None: an agent older than 0.6 does not say its interval


class Watching(BaseModel):
    services: int = 0
    processes: int = 0
    log_sources: int = 0
    watched_files: int = 0


class Delivery(BaseModel):
    buffered_snapshots: int = 0
    dropped_snapshots: int = 0
    buffered_logs: int = 0
    dropped_logs: int = 0


class AgentRow(BaseModel):
    server_id: uuid.UUID
    server_name: str
    group_name: str | None
    environment: Environment
    server_status: ServerStatus
    health: Literal["ok", "warning", "critical", "none"]  # "none": no agent yet
    agent_version: str | None
    hostname: str | None
    last_ip: str | None
    last_seen_at: datetime | None
    interval_seconds: float | None
    reporting: Reporting
    delivery: Delivery | None
    watching: Watching | None
    issues: list[Issue]


class AgentSummary(BaseModel):
    total: int
    ok: int
    needs_attention: int
    not_reporting: int
    no_agent: int
    newest_version: str | None


class AgentPage(BaseModel):
    summary: AgentSummary
    items: list[AgentRow]
    total: int  # rows matching the filter, before paging


class WatchedService(BaseModel):
    name: str
    state: str | None  # active / failed / inactive ...; None = not in the last report
    ok: bool


class WatchedProcess(BaseModel):
    name: str
    running: bool | None
    instances: int | None


class WatchedFileState(BaseModel):
    path: str
    status: str | None  # ok / missing / unreadable; None = no security state yet
    last_change_at: datetime | None


class AgentDetail(BaseModel):
    row: AgentRow
    machine_id: str | None
    platform: str | None
    platform_release: str | None
    boot_time: datetime | None
    enrolled_at: datetime | None
    last_report_at: datetime | None
    journald: bool
    auth_events: bool
    security: bool
    log_files: list[str]
    services: list[WatchedService]
    processes: list[WatchedProcess]
    watched_files: list[WatchedFileState]
    restart_allowed: list[str]
    collector_errors: list[str]
    alerts: list[AlertRead]
    security_events: list[SecurityEventRead]
    pending_incidents: list[IncidentSummary]
