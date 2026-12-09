from collections.abc import Iterable
from types import ModuleType
from typing import Any

import psutil

from sentinel_agent.schemas import ProcessMetrics


def _normalize(name: str) -> str:
    name = name.lower()
    return name.removesuffix(".exe")


class ProcessCollector:
    """Watches processes by name and reports one aggregate per name (all instances).

    A watched name with no running instance is reported as `running=False`, which is
    exactly what an alert rule needs. `Process` objects are kept between calls because
    `cpu_percent()` measures against that same object's previous call.
    """

    name = "processes"

    def __init__(self, names: Iterable[str], ps: ModuleType = psutil) -> None:
        self._ps = ps
        self._watched = {_normalize(n): n for n in names}
        self._tracked: dict[int, Any] = {}

    def collect(self) -> list[ProcessMetrics]:
        if not self._watched:
            return []

        totals: dict[str, list[float]] = {key: [0, 0.0, 0] for key in self._watched}
        seen: set[int] = set()
        for proc in self._ps.process_iter(["name"]):
            key = _normalize(proc.info.get("name") or "")
            if key not in self._watched:
                continue
            tracked = self._tracked.setdefault(proc.pid, proc)
            try:
                with tracked.oneshot():
                    cpu = tracked.cpu_percent(interval=None)  # 0.0 on a pid's first sample
                    rss = tracked.memory_info().rss
            except (self._ps.NoSuchProcess, self._ps.AccessDenied, self._ps.ZombieProcess):
                continue
            seen.add(proc.pid)
            totals[key][0] += 1
            totals[key][1] += cpu
            totals[key][2] += rss

        # Forget processes that exited, so the cache cannot grow without bound.
        self._tracked = {pid: p for pid, p in self._tracked.items() if pid in seen}

        return [
            ProcessMetrics(
                name=self._watched[key],
                running=count > 0,
                instance_count=int(count),
                cpu_percent=round(cpu, 2),
                memory_rss_bytes=int(rss),
            )
            for key, (count, cpu, rss) in totals.items()
        ]
