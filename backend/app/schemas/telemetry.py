"""Read models for the dashboard: latest state, time series, logs, fleet summary."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import LogLevel, LogSource
from app.schemas.agent_api import (
    CpuIn,
    DiskIn,
    MemoryIn,
    NetworkIn,
    ProcessIn,
    ServiceIn,
    TopProcessIn,
)
from app.schemas.common import ORMModel

TimeRange = Literal["1h", "6h", "24h", "7d"]
SeriesMetric = Literal["cpu", "memory", "disk", "network"]


class LatestState(BaseModel):
    """The most recent snapshot of one server; every field null until data arrives."""

    collected_at: datetime | None = None
    uptime_seconds: int | None = None
    cpu: CpuIn | None = None
    memory: MemoryIn | None = None
    disks: list[DiskIn] = []
    network: list[NetworkIn] = []
    processes: list[ProcessIn] = []
    services: list[ServiceIn] = []
    top_processes: list[TopProcessIn] = []
    collector_errors: list[str] = []


class Point(BaseModel):
    t: datetime
    v: float


class Series(BaseModel):
    name: str
    points: list[Point]


class TimeSeries(BaseModel):
    metric: SeriesMetric
    range: TimeRange
    bucket_seconds: int
    unit: Literal["percent", "bytes_per_second"]
    series: list[Series]


class LogEntryRead(ORMModel):
    id: int
    source: LogSource
    source_name: str
    level: LogLevel
    message: str
    logged_at: datetime


class LogPage(BaseModel):
    items: list[LogEntryRead]
    next_cursor: str | None = Field(
        description="Pass as `cursor` to get the next (older) page; null on the last page."
    )


class StatusCounts(BaseModel):
    total: int = 0
    pending: int = 0
    healthy: int = 0
    warning: int = 0
    critical: int = 0
    offline: int = 0


class GroupHealth(BaseModel):
    id: uuid.UUID
    name: str
    min_healthy_servers: int | None
    servers: StatusCounts
    degraded: bool


class FleetSummary(BaseModel):
    servers: StatusCounts
    active_alerts: int
    pending_incidents: int = 0
    groups: list[GroupHealth]


class ServerVitals(BaseModel):
    """The few numbers the fleet board shows for every server."""

    server_id: uuid.UUID
    collected_at: datetime
    cpu_percent: float | None
    memory_percent: float | None
    disk_max_percent: float | None
