from types import ModuleType
from typing import Any

import psutil

from sentinel_agent.schemas import TopProcess

_ATTRS = ["name", "username", "status", "create_time", "num_threads", "memory_info"]


class TopProcessCollector:
    """The heaviest processes right now, whatever their name: the "what was running?"
    part of an incident.

    Reports the union of the top N by CPU and the top N by memory. CPU is a share of the
    whole machine (divided by the core count), the way Task Manager shows it, so a busy
    process on a 4-core server reads 25%, not 100%.

    Command lines are deliberately not collected: they often contain secrets
    (passwords, tokens passed as arguments) and would end up stored on the server.
    """

    name = "top_processes"

    def __init__(self, limit: int, ps: ModuleType = psutil) -> None:
        self._ps = ps
        self.limit = limit
        self._tracked: dict[int, Any] = {}
        self._cores = max(ps.cpu_count() or 1, 1)

    def collect(self) -> list[TopProcess]:
        if self.limit <= 0:
            return []
        rows: list[TopProcess] = []
        seen: set[int] = set()
        for proc in self._ps.process_iter(_ATTRS):
            # Keep the same Process object: cpu_percent() measures since its last call.
            tracked = self._tracked.setdefault(proc.pid, proc)
            try:
                cpu = tracked.cpu_percent(interval=None) / self._cores
            except (self._ps.NoSuchProcess, self._ps.AccessDenied, self._ps.ZombieProcess):
                continue
            info = proc.info
            memory = info.get("memory_info")
            if memory is None:
                continue  # no access to this process' memory: skip rather than report 0
            seen.add(proc.pid)
            rows.append(
                TopProcess(
                    pid=proc.pid,
                    name=(info.get("name") or "?")[:255],
                    username=info.get("username"),
                    status=info.get("status") or "unknown",
                    cpu_percent=round(min(max(cpu, 0.0), 100.0), 2),
                    memory_rss_bytes=int(memory.rss),
                    threads=info.get("num_threads"),
                    started_at=info.get("create_time"),
                )
            )
        self._tracked = {pid: p for pid, p in self._tracked.items() if pid in seen}

        by_cpu = sorted(rows, key=lambda r: r.cpu_percent, reverse=True)[: self.limit]
        by_memory = sorted(rows, key=lambda r: r.memory_rss_bytes, reverse=True)[: self.limit]
        chosen = {r.pid: r for r in [*by_cpu, *by_memory]}
        return sorted(
            chosen.values(), key=lambda r: (r.cpu_percent, r.memory_rss_bytes), reverse=True
        )
