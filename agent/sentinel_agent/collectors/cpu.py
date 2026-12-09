import logging
from types import ModuleType

import psutil

from sentinel_agent.schemas import CpuMetrics

logger = logging.getLogger(__name__)


class CpuCollector:
    """CPU utilization averaged over the time since the previous call.

    `cpu_percent(interval=None)` is non-blocking: it compares against the previous call
    instead of sleeping. The constructor makes a priming call, so the first real sample
    already covers one full collection interval.
    """

    name = "cpu"

    def __init__(self, ps: ModuleType = psutil) -> None:
        self._ps = ps
        self._load_warned = False
        self._ps.cpu_percent(interval=None, percpu=True)

    def collect(self) -> CpuMetrics:
        per_core: list[float] = self._ps.cpu_percent(interval=None, percpu=True)
        core_count = len(per_core) or self._ps.cpu_count() or 1
        total = sum(per_core) / len(per_core) if per_core else 0.0

        # Load average is optional: on Windows psutil emulates it with Performance
        # Counters, which can be disabled. Losing it must not cost us CPU usage itself.
        load: tuple[float, float, float] | tuple[None, None, None]
        try:
            load = self._ps.getloadavg()
        except (AttributeError, OSError, RuntimeError) as exc:
            if not self._load_warned:
                logger.warning("load_average_unavailable", extra={"reason": str(exc)})
                self._load_warned = True
            load = (None, None, None)

        return CpuMetrics(
            percent=round(total, 2),
            per_core=[round(value, 2) for value in per_core],
            core_count=core_count,
            load_1m=load[0],
            load_5m=load[1],
            load_15m=load[2],
        )
