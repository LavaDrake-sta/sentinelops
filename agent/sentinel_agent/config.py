"""Agent configuration: a YAML file, optionally overridden by environment variables.

Precedence: environment variable > YAML file > default.
The token can be inline (`token`) or read from a root-only file (`token_file`), which is
the recommended setup on a real server: the YAML can then be world-readable.
"""

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    field_validator,
    model_validator,
)

from sentinel_agent.security.state import DEFAULT_WATCHED_FILES

ENV_PREFIX = "SENTINEL_AGENT_"
# systemd unit names: letters, digits and :-_.@\ ; must not start with "-" (would look like a flag).
_UNIT_NAME = re.compile(r"^[A-Za-z0-9:_.@\\][A-Za-z0-9:_.@\\-]*$")
_UNIT_SUFFIXES = (".service", ".socket", ".timer", ".mount", ".target", ".path")

DEFAULT_IGNORED_FILESYSTEMS = [
    "autofs", "binfmt_misc", "bpf", "cgroup", "cgroup2", "configfs", "debugfs", "devpts",
    "devtmpfs", "efivarfs", "fusectl", "hugetlbfs", "mqueue", "nsfs", "overlay", "proc",
    "pstore", "ramfs", "rpc_pipefs", "securityfs", "squashfs", "sysfs", "tmpfs", "tracefs",
]  # fmt: skip
DEFAULT_IGNORED_INTERFACE_PREFIXES = ["lo", "Loopback", "veth", "docker", "br-", "vEthernet"]


class CollectionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    processes: list[str] = Field(default_factory=list, description="Process names to watch")
    services: list[str] = Field(default_factory=list, description="systemd units to watch")
    top_processes: int = Field(
        default=10, ge=0, le=50, description="Report the N heaviest processes by CPU and by memory"
    )
    ignored_filesystems: list[str] = Field(
        default_factory=lambda: list(DEFAULT_IGNORED_FILESYSTEMS)
    )
    ignored_interface_prefixes: list[str] = Field(
        default_factory=lambda: list(DEFAULT_IGNORED_INTERFACE_PREFIXES)
    )

    @field_validator("services")
    @classmethod
    def _validate_units(cls, units: list[str]) -> list[str]:
        return normalize_units(units)


class LogsConfig(BaseModel):
    """Log shipping. Only warnings and errors are sent (see docs/adr/0006)."""

    model_config = ConfigDict(extra="forbid")

    journald: bool = True
    files: list[Path] = Field(default_factory=list, description="Application log files to tail")
    agent: bool = Field(default=True, description="Ship the agent's own warnings and errors")
    buffer_max_entries: int = Field(default=5000, ge=1, le=100_000)
    max_entries_per_request: int = Field(default=500, ge=1, le=1000)


def normalize_units(units: list[str]) -> list[str]:
    normalized = []
    for unit in units:
        if not _UNIT_NAME.fullmatch(unit):
            raise ValueError(f"invalid systemd unit name: {unit!r}")
        normalized.append(unit if unit.endswith(_UNIT_SUFFIXES) else f"{unit}.service")
    return normalized


class RecoveryConfig(BaseModel):
    """Controlled recovery (docs/adr/0008). Off unless turned on here, on the host itself:
    this list is the last word, whatever the dashboard asks for."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    restart_services: list[str] = Field(
        default_factory=list, description="systemd units the dashboard may restart"
    )
    timeout_seconds: float = Field(default=60, gt=0, le=600)

    @field_validator("restart_services")
    @classmethod
    def _validate_units(cls, units: list[str]) -> list[str]:
        return normalize_units(units)


class SecurityConfig(BaseModel):
    """Host security signals (see docs/security.md)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    auth_events: bool = Field(default=True, description="Logins and sudo from the journal")
    watched_files: list[str] = Field(
        default_factory=lambda: list(DEFAULT_WATCHED_FILES),
        description="Paths or glob patterns whose content changes are reported",
    )
    buffer_max_events: int = Field(default=5000, ge=1, le=100_000)


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_url: HttpUrl
    token: SecretStr | None = None
    token_file: Path | None = None
    allow_insecure_http: bool = Field(
        default=False, description="Permit http:// API URLs (local development only)"
    )
    verify_tls: bool = True
    ca_bundle: Path | None = None

    interval_seconds: float = Field(default=15, ge=1, le=3600)
    request_timeout_seconds: float = Field(default=10, gt=0, le=120)
    max_snapshots_per_request: int = Field(default=20, ge=1, le=500)
    buffer_max_snapshots: int = Field(default=1000, ge=1, le=100_000)
    backoff_base_seconds: float = Field(default=2, gt=0)
    backoff_max_seconds: float = Field(default=300, gt=0)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    collection: CollectionConfig = Field(default_factory=CollectionConfig)
    logs: LogsConfig = Field(default_factory=LogsConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    recovery: RecoveryConfig = Field(default_factory=RecoveryConfig)

    # Defaults: /var/lib/sentinelops and /run/sentinelops when run by systemd.
    state_dir: Path | None = None
    lock_file: Path | None = None

    @model_validator(mode="after")
    def _check(self) -> "AgentConfig":
        if (self.token is None) == (self.token_file is None):
            raise ValueError("set exactly one of 'token' or 'token_file'")
        if self.api_url.scheme == "http" and not self.allow_insecure_http:
            raise ValueError("api_url must use https (set allow_insecure_http for local dev)")
        if self.backoff_max_seconds < self.backoff_base_seconds:
            raise ValueError("backoff_max_seconds must be >= backoff_base_seconds")
        return self

    def resolve_token(self) -> str:
        if self.token is not None:
            token = self.token.get_secret_value()
        else:
            assert self.token_file is not None  # noqa: S101 - guaranteed by _check
            token = self.token_file.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError("agent token is empty")
        return token

    @property
    def metrics_endpoint(self) -> str:
        return str(self.api_url).rstrip("/") + "/api/agent/v1/metrics"


# Environment variable -> (path in the config dict, is it a comma-separated list?)
_ENV_FIELDS: dict[str, tuple[tuple[str, ...], bool]] = {
    "API_URL": (("api_url",), False),
    "TOKEN": (("token",), False),
    "TOKEN_FILE": (("token_file",), False),
    "ALLOW_INSECURE_HTTP": (("allow_insecure_http",), False),
    "VERIFY_TLS": (("verify_tls",), False),
    "CA_BUNDLE": (("ca_bundle",), False),
    "INTERVAL_SECONDS": (("interval_seconds",), False),
    "LOG_LEVEL": (("log_level",), False),
    "PROCESSES": (("collection", "processes"), True),
    "SERVICES": (("collection", "services"), True),
    "TOP_PROCESSES": (("collection", "top_processes"), False),
    "LOG_FILES": (("logs", "files"), True),
    "JOURNALD": (("logs", "journald"), False),
    "STATE_DIR": (("state_dir",), False),
    "RECOVERY_ENABLED": (("recovery", "enabled"), False),
    "RESTART_SERVICES": (("recovery", "restart_services"), True),
}


def _apply_env(data: dict[str, Any], env: Mapping[str, str]) -> None:
    for suffix, (path, is_list) in _ENV_FIELDS.items():
        raw = env.get(ENV_PREFIX + suffix)
        if raw is None:
            continue
        value: Any = [item.strip() for item in raw.split(",") if item.strip()] if is_list else raw
        target = data
        for key in path[:-1]:
            target = target.setdefault(key, {})
        target[path[-1]] = value


def load_config(path: Path | None, env: Mapping[str, str] | None = None) -> AgentConfig:
    data: dict[str, Any] = {}
    if path is not None:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if loaded is not None and not isinstance(loaded, dict):
            raise ValueError(f"{path}: top level must be a mapping")
        data = loaded or {}
    _apply_env(data, os.environ if env is None else env)
    return AgentConfig.model_validate(data)
