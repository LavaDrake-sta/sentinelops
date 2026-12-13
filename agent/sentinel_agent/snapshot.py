"""Assembles one Snapshot from all collectors.

Each collector is isolated: if one fails (a permission error, a missing tool), the
snapshot is still sent with the other metrics and the failure is named in
`collector_errors`, so the server sees partial data instead of silence.
"""

import logging
import platform
import socket
import time
from collections.abc import Callable
from datetime import UTC, datetime
from types import ModuleType
from typing import TypeVar

import psutil

from sentinel_agent import __version__
from sentinel_agent.collectors.cpu import CpuCollector
from sentinel_agent.collectors.disk import DiskCollector
from sentinel_agent.collectors.memory import MemoryCollector
from sentinel_agent.collectors.network import NetworkCollector
from sentinel_agent.collectors.processes import ProcessCollector
from sentinel_agent.collectors.services import (
    Runner,
    ServiceCollector,
    run_command,
    systemd_is_running,
)
from sentinel_agent.collectors.top_processes import TopProcessCollector
from sentinel_agent.config import AgentConfig, CollectionConfig, SecurityConfig
from sentinel_agent.identity import read_machine_id
from sentinel_agent.schemas import AgentInfo, MonitoringScope, RecoveryOffer, Snapshot
from sentinel_agent.security.state import SecurityStateCollector

logger = logging.getLogger(__name__)
T = TypeVar("T")


def build_scope(config: AgentConfig) -> MonitoringScope:
    """What this agent watches, as configured (shown on the dashboard's agent page)."""
    return MonitoringScope(
        interval_seconds=config.interval_seconds,
        services=config.collection.services,
        processes=config.collection.processes,
        journald=config.logs.journald,
        log_files=[str(f) for f in config.logs.files],
        security=config.security.enabled,
        auth_events=config.security.enabled and config.security.auth_events,
        watched_files=config.security.watched_files if config.security.enabled else [],
    )


def build_agent_info(
    ps: ModuleType = psutil,
    recovery: RecoveryOffer | None = None,
    scope: MonitoringScope | None = None,
) -> AgentInfo:
    return AgentInfo(
        recovery=recovery,
        scope=scope,
        agent_version=__version__,
        hostname=socket.gethostname(),
        platform=platform.system(),
        platform_release=platform.release(),
        boot_time=datetime.fromtimestamp(ps.boot_time(), UTC),
        machine_id=read_machine_id(),
    )


class SnapshotCollector:
    def __init__(
        self,
        config: CollectionConfig,
        ps: ModuleType = psutil,
        service_runner: Runner = run_command,
        systemctl_path: str | None = None,
        systemd_running: Callable[[], bool] = systemd_is_running,
        security: SecurityConfig | None = None,
    ) -> None:
        self._ps = ps
        self.security = (
            SecurityStateCollector(security.watched_files, ps)
            if security is not None and security.enabled
            else None
        )
        self.cpu = CpuCollector(ps)
        self.memory = MemoryCollector(ps)
        self.disks = DiskCollector(config.ignored_filesystems, ps)
        self.network = NetworkCollector(config.ignored_interface_prefixes, ps)
        self.processes = ProcessCollector(config.processes, ps)
        self.top_processes = TopProcessCollector(config.top_processes, ps)
        self.services = ServiceCollector(
            config.services, service_runner, systemctl_path, systemd_running
        )

    def collect(self) -> Snapshot:
        errors: list[str] = []

        def safe(name: str, fn: Callable[[], T]) -> T | None:
            try:
                return fn()
            except Exception:
                logger.exception("collector_failed", extra={"collector": name})
                errors.append(name)
                return None

        uptime = safe("uptime", lambda: int(time.time() - self._ps.boot_time())) or 0
        return Snapshot(
            collected_at=datetime.now(UTC),
            uptime_seconds=max(uptime, 0),
            cpu=safe(self.cpu.name, self.cpu.collect),
            memory=safe(self.memory.name, self.memory.collect),
            disks=safe(self.disks.name, self.disks.collect) or [],
            network=safe(self.network.name, self.network.collect) or [],
            processes=safe(self.processes.name, self.processes.collect) or [],
            services=safe(self.services.name, self.services.collect) or [],
            top_processes=safe(self.top_processes.name, self.top_processes.collect) or [],
            security=safe(self.security.name, self.security.collect) if self.security else None,
            collector_errors=errors,
        )
