"""Payloads exchanged with agents.

Mirrors `agent/sentinel_agent/schemas.py` (schema version 1). The backend validates
strictly: these models are the boundary between untrusted machines and the database.
"""

import uuid
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, IPvAnyAddress, StringConstraints

from app.models.enums import Environment, LogLevel, LogSource

MAX_SNAPSHOTS_PER_BATCH = 500
MAX_LOG_ENTRIES_PER_BATCH = 1000

Percent = Annotated[float, Field(ge=0, le=100)]
NonNegative = Annotated[int, Field(ge=0)]
ShortText = Annotated[str, StringConstraints(max_length=255)]
MachineId = Annotated[str, StringConstraints(min_length=8, max_length=128, pattern=r"^[\w.-]+$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore")  # newer agents may send extra fields


class CpuIn(_Strict):
    percent: Percent
    per_core: list[Percent] = Field(max_length=1024)
    core_count: int = Field(ge=1, le=4096)
    load_1m: float | None = Field(default=None, ge=0)
    load_5m: float | None = Field(default=None, ge=0)
    load_15m: float | None = Field(default=None, ge=0)


class MemoryIn(_Strict):
    total_bytes: NonNegative
    used_bytes: NonNegative
    available_bytes: NonNegative
    percent: Percent
    swap_total_bytes: NonNegative | None = None
    swap_used_bytes: NonNegative | None = None
    swap_percent: Percent | None = None


class DiskIn(_Strict):
    mountpoint: Annotated[str, StringConstraints(max_length=512)]
    device: Annotated[str, StringConstraints(max_length=512)]
    fstype: Annotated[str, StringConstraints(max_length=64)]
    total_bytes: NonNegative
    used_bytes: NonNegative
    free_bytes: NonNegative
    percent: Percent


class NetworkIn(_Strict):
    interface: ShortText
    bytes_sent_per_sec: float = Field(ge=0)
    bytes_recv_per_sec: float = Field(ge=0)
    packets_sent_per_sec: float = Field(ge=0)
    packets_recv_per_sec: float = Field(ge=0)
    errors_in: NonNegative
    errors_out: NonNegative
    drops_in: NonNegative
    drops_out: NonNegative


class ProcessIn(_Strict):
    name: ShortText
    running: bool
    instance_count: NonNegative
    cpu_percent: float = Field(ge=0)
    memory_rss_bytes: NonNegative


class TopProcessIn(_Strict):
    pid: NonNegative
    name: ShortText
    username: ShortText | None
    status: Annotated[str, StringConstraints(max_length=32)]
    cpu_percent: float = Field(ge=0, le=100)
    memory_rss_bytes: NonNegative
    threads: NonNegative | None = None
    started_at: float | None = None


class SessionIn(_Strict):
    user: ShortText
    terminal: ShortText | None = None
    host: ShortText | None = None
    started_at: AwareDatetime


class ListeningSocketIn(_Strict):
    protocol: Literal["tcp", "tcp6"]
    address: Annotated[str, StringConstraints(max_length=64)]
    port: int = Field(ge=0, le=65535)
    pid: NonNegative | None = None
    process: ShortText | None = None


class WatchedFileIn(_Strict):
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    status: Literal["ok", "missing", "unreadable"]
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None
    size_bytes: NonNegative | None = None
    modified_at: AwareDatetime | None = None


class SecurityStateIn(_Strict):
    sessions: list[SessionIn] = Field(max_length=500)
    listening: list[ListeningSocketIn] = Field(max_length=2000)
    files: list[WatchedFileIn] = Field(max_length=500)


class ServiceIn(_Strict):
    name: ShortText
    load_state: Annotated[str, StringConstraints(max_length=32)]
    active_state: Annotated[str, StringConstraints(max_length=32)]
    sub_state: Annotated[str, StringConstraints(max_length=32)]


class SnapshotIn(_Strict):
    collected_at: AwareDatetime
    uptime_seconds: NonNegative
    cpu: CpuIn | None
    memory: MemoryIn | None
    disks: list[DiskIn] = Field(max_length=256)
    network: list[NetworkIn] = Field(max_length=256)
    processes: list[ProcessIn] = Field(max_length=256)
    services: list[ServiceIn] = Field(max_length=256)
    # Optional: agents before 0.3 do not send it.
    top_processes: list[TopProcessIn] = Field(default_factory=list, max_length=100)
    # Agents >= 0.4 with the security module on.
    security: SecurityStateIn | None = None
    collector_errors: list[Annotated[str, StringConstraints(max_length=32)]] = Field(
        default_factory=list, max_length=16
    )


# systemd unit names: letters, digits and :-_.@\ ; never starting with "-" (a flag).
UnitName = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=255, pattern=r"^[A-Za-z0-9:_.@\\][A-Za-z0-9:_.@\\-]*$"
    ),
]


class RecoveryCapabilitiesIn(_Strict):
    """What the agent's local allowlist permits (agent >= 0.5). The server never queues
    an action the agent has not offered; the agent checks again before running it."""

    restart_service: list[UnitName] = Field(default_factory=list, max_length=100)
    health_check: list[UnitName] = Field(default_factory=list, max_length=100)


class MonitoringScopeIn(_Strict):
    """What the agent watches, from its configuration (agent >= 0.6)."""

    interval_seconds: float = Field(gt=0, le=3600)
    services: list[Annotated[str, StringConstraints(max_length=255)]] = Field(
        default_factory=list, max_length=200
    )
    processes: list[Annotated[str, StringConstraints(max_length=255)]] = Field(
        default_factory=list, max_length=200
    )
    journald: bool = False
    log_files: list[Annotated[str, StringConstraints(max_length=1024)]] = Field(
        default_factory=list, max_length=100
    )
    security: bool = False
    auth_events: bool = False
    watched_files: list[Annotated[str, StringConstraints(max_length=1024)]] = Field(
        default_factory=list, max_length=200
    )


class DeliveryStatsIn(_Strict):
    buffered_snapshots: int = Field(default=0, ge=0)
    dropped_snapshots: int = Field(default=0, ge=0)
    buffered_logs: int = Field(default=0, ge=0)
    dropped_logs: int = Field(default=0, ge=0)


class AgentInfoIn(_Strict):
    agent_version: Annotated[str, StringConstraints(max_length=32)]
    hostname: ShortText
    platform: Annotated[str, StringConstraints(max_length=64)]
    platform_release: Annotated[str, StringConstraints(max_length=128)]
    boot_time: AwareDatetime
    machine_id: MachineId | None = None  # agents from v0.2 on
    recovery: RecoveryCapabilitiesIn | None = None  # agents from v0.5 on
    scope: MonitoringScopeIn | None = None  # agents from v0.6 on
    delivery: DeliveryStatsIn | None = None  # agents from v0.6 on


class MetricsBatchIn(_Strict):
    schema_version: Literal[1]
    agent: AgentInfoIn
    snapshots: list[SnapshotIn] = Field(min_length=1, max_length=MAX_SNAPSHOTS_PER_BATCH)


class IngestResult(BaseModel):
    accepted: int
    duplicates: int


# ---------------------------------------------------------------- logs


class LogEntryIn(_Strict):
    source: LogSource
    source_name: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    level: LogLevel
    # Longer messages are truncated server-side, not rejected.
    message: Annotated[str, StringConstraints(min_length=1, max_length=65536)]
    logged_at: AwareDatetime
    dedup_key: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class LogBatchIn(_Strict):
    entries: list[LogEntryIn] = Field(min_length=1, max_length=MAX_LOG_ENTRIES_PER_BATCH)


class SecurityEventIn(_Strict):
    kind: Literal["login_failed", "invalid_user", "login_succeeded", "sudo", "sudo_failed"]
    occurred_at: AwareDatetime
    user: ShortText | None = None
    source_ip: IPvAnyAddress | None = None
    message: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    detail: dict[
        Annotated[str, StringConstraints(max_length=64)],
        Annotated[str, StringConstraints(max_length=500)],
    ] = Field(default_factory=dict, max_length=20)
    dedup_key: Annotated[str, StringConstraints(min_length=8, max_length=64)]


class SecurityEventBatchIn(_Strict):
    events: list[SecurityEventIn] = Field(min_length=1, max_length=MAX_LOG_ENTRIES_PER_BATCH)


# ---------------------------------------------------------------- enrollment


class EnrollRequest(_Strict):
    join_token: Annotated[str, StringConstraints(min_length=20, max_length=128)]
    hostname: ShortText
    machine_id: MachineId
    platform: Annotated[str, StringConstraints(max_length=64)] | None = None


class EnrollResponse(BaseModel):
    server_id: str
    server_name: str
    agent_token: str
    environment: Environment


# ---------------------------------------------------------------- recovery commands


class RecoveryCommandOut(BaseModel):
    id: uuid.UUID
    action_type: str
    target: str
    expires_at: AwareDatetime


class RecoveryClaimOut(BaseModel):
    commands: list[RecoveryCommandOut]


MAX_RECOVERY_OUTPUT = 8000


class RecoveryResultIn(_Strict):
    succeeded: bool
    exit_code: int | None = None
    output: Annotated[str, StringConstraints(max_length=MAX_RECOVERY_OUTPUT)] = ""
    started_at: AwareDatetime
    finished_at: AwareDatetime
