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


class LoginSession(BaseModel):
    """Someone logged in right now (SSH, SSM shell, console)."""

    user: str
    terminal: str | None
    host: str | None = Field(description="Remote address the session came from, if any")
    started_at: AwareDatetime


class ListeningSocket(BaseModel):
    protocol: Literal["tcp", "tcp6"]
    address: str
    port: int = Field(ge=0, le=65535)
    pid: int | None
    process: str | None = Field(description="Known only for processes the agent may inspect")


class WatchedFile(BaseModel):
    path: str
    status: Literal["ok", "missing", "unreadable"]
    sha256: str | None = None
    size_bytes: int | None = None
    modified_at: AwareDatetime | None = None


class SecurityState(BaseModel):
    """Point-in-time security state; the server compares consecutive states."""

    sessions: list[LoginSession]
    listening: list[ListeningSocket]
    files: list[WatchedFile]


SecurityEventKind = Literal[
    "login_failed", "invalid_user", "login_succeeded", "sudo", "sudo_failed",
]  # fmt: skip


class SecurityEvent(BaseModel):
    """An authentication event read from the system journal."""

    kind: SecurityEventKind
    occurred_at: AwareDatetime
    user: str | None
    source_ip: str | None
    message: str = Field(max_length=2000)
    detail: dict[str, str] = Field(default_factory=dict)
    dedup_key: str = Field(min_length=8, max_length=64)


class SecurityEventBatch(BaseModel):
    schema_version: Literal[1] = 1
    events: list[SecurityEvent]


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
    security: SecurityState | None = None
    collector_errors: list[str] = Field(
        default_factory=list, description="Collectors that failed during this cycle"
    )


class RecoveryOffer(BaseModel):
    """What this host's local allowlist permits (sent so the dashboard offers only these)."""

    restart_service: list[str] = Field(default_factory=list)
    health_check: list[str] = Field(default_factory=list)


class RecoveryCommand(BaseModel):
    """An action handed out by the API. Bounded, so a hostile answer stays small; unknown
    fields are ignored rather than refused, so a newer API does not break older agents.
    The real gate is RecoveryExecutor's local allowlist, not this schema."""

    id: str = Field(min_length=1, max_length=64)
    action_type: str = Field(min_length=1, max_length=64)
    target: str = Field(min_length=1, max_length=256)
    expires_at: AwareDatetime


class RecoveryClaim(BaseModel):
    commands: list[RecoveryCommand] = Field(max_length=10)


class RecoveryResult(BaseModel):
    succeeded: bool
    exit_code: int | None = None
    output: str = Field(default="", max_length=8000)
    started_at: AwareDatetime
    finished_at: AwareDatetime


class MonitoringScope(BaseModel):
    """What this agent was told to watch (agent >= 0.6), so the dashboard can show it."""

    interval_seconds: float
    services: list[str] = Field(default_factory=list)
    processes: list[str] = Field(default_factory=list)
    journald: bool = False
    log_files: list[str] = Field(default_factory=list)
    security: bool = False
    auth_events: bool = False
    watched_files: list[str] = Field(default_factory=list)


class DeliveryStats(BaseModel):
    """How well delivery is going, as of this batch: waiting to be sent, and lost."""

    buffered_snapshots: int = 0
    dropped_snapshots: int = 0
    buffered_logs: int = 0
    dropped_logs: int = 0


class AgentInfo(BaseModel):
    agent_version: str
    hostname: str
    platform: str
    platform_release: str
    boot_time: AwareDatetime
    machine_id: str | None = None
    recovery: RecoveryOffer | None = None  # None: recovery is off on this host
    scope: MonitoringScope | None = None  # agents from v0.6 on
    delivery: DeliveryStats | None = None  # agents from v0.6 on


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
