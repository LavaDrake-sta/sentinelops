"""Wire format between the agent and the API (schema version 1).

The backend validates the same shape on ingestion (Phase 5). Every snapshot carries
its own `collected_at`, so the API can de-duplicate a batch that was re-sent after a
timeout by (agent, collected_at) instead of storing it twice.
"""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

LogLevel = Literal["warning", "error", "critical"]
LogSource = Literal["journald", "file", "agent"]

SCHEMA_VERSION: Literal[1] = 1


class CpuMetrics(BaseModel):
    percent: float = Field(ge=0)
    per_core: list[float]
    core_count: int = Field(ge=1)
    load_1m: float | None = None
    load_5m: float | None = None
    load_15m: float | None = None


class MemoryMetrics(BaseModel):
    total_bytes: int = Field(ge=0)
    used_bytes: int = Field(ge=0)
    available_bytes: int = Field(ge=0)
    percent: float = Field(ge=0)
    swap_total_bytes: int | None = Field(default=None, ge=0)
    swap_used_bytes: int | None = Field(default=None, ge=0)
    swap_percent: float | None = Field(default=None, ge=0)


class DiskMetrics(BaseModel):
    mountpoint: str
    device: str
    fstype: str
    total_bytes: int = Field(ge=0)
    used_bytes: int = Field(ge=0)
    free_bytes: int = Field(ge=0)
    percent: float = Field(ge=0)


class NetworkMetrics(BaseModel):
    interface: str
    bytes_sent_per_sec: float = Field(ge=0)
    bytes_recv_per_sec: float = Field(ge=0)
    packets_sent_per_sec: float = Field(ge=0)
    packets_recv_per_sec: float = Field(ge=0)
    errors_in: int = Field(ge=0, description="Cumulative since boot")
    errors_out: int = Field(ge=0, description="Cumulative since boot")
    drops_in: int = Field(ge=0, description="Cumulative since boot")
    drops_out: int = Field(ge=0, description="Cumulative since boot")


class ProcessMetrics(BaseModel):
    """Aggregate over every running instance of a watched process name."""

    name: str
    running: bool
    instance_count: int = Field(ge=0)
    cpu_percent: float = Field(ge=0)
    memory_rss_bytes: int = Field(ge=0)


class TopProcess(BaseModel):
    """One of the heaviest processes at collection time (by CPU or by memory)."""

    pid: int = Field(ge=0)
    name: str
    username: str | None
    status: str
    cpu_percent: float = Field(ge=0, le=100, description="Share of the whole machine")
    memory_rss_bytes: int = Field(ge=0)
    threads: int | None = Field(default=None, ge=0)
    started_at: float | None = Field(default=None, description="Unix time the process started")


class ServiceStatus(BaseModel):
    name: str
    load_state: str
    active_state: str
    sub_state: str


class Snapshot(BaseModel):
    collected_at: AwareDatetime
    uptime_seconds: int = Field(ge=0)
    cpu: CpuMetrics | None
    memory: MemoryMetrics | None
    disks: list[DiskMetrics]
    network: list[NetworkMetrics]
    processes: list[ProcessMetrics]
    services: list[ServiceStatus]
    top_processes: list[TopProcess] = Field(default_factory=list)
    collector_errors: list[str] = Field(
        default_factory=list, description="Collectors that failed during this cycle"
    )


class AgentInfo(BaseModel):
    agent_version: str
    hostname: str
    platform: str
    platform_release: str
    boot_time: AwareDatetime
    machine_id: str | None = None


class MetricsBatch(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    agent: AgentInfo
    snapshots: list[Snapshot] = Field(min_length=1)


class LogEntry(BaseModel):
    source: LogSource
    source_name: str
    level: LogLevel
    message: str
    logged_at: AwareDatetime
    dedup_key: str = Field(description="Stable per line, so a re-sent batch is not stored twice")


class LogBatch(BaseModel):
    entries: list[LogEntry] = Field(min_length=1)
