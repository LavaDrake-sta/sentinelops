import logging
from types import ModuleType

import psutil

from sentinel_agent.schemas import MemoryMetrics

logger = logging.getLogger(__name__)


class MemoryCollector:
    name = "memory"

    def __init__(self, ps: ModuleType = psutil) -> None:
        self._ps = ps
        self._swap_warned = False

    def collect(self) -> MemoryMetrics:
        vm = self._ps.virtual_memory()
        swap_total = swap_used = None
        swap_percent = None
        # Swap is optional: on Windows it comes from Performance Counters, which can be
        # disabled. RAM figures are still reported when it fails.
        try:
            swap = self._ps.swap_memory()
            swap_total, swap_used, swap_percent = swap.total, swap.used, round(swap.percent, 2)
        except (OSError, RuntimeError) as exc:
            if not self._swap_warned:
                logger.warning("swap_unavailable", extra={"reason": str(exc)})
                self._swap_warned = True
        return MemoryMetrics(
            total_bytes=vm.total,
            # "used" differs by OS; total - available is the portable, meaningful number.
            used_bytes=max(vm.total - vm.available, 0),
            available_bytes=vm.available,
            percent=round(vm.percent, 2),
            swap_total_bytes=swap_total,
            swap_used_bytes=swap_used,
            swap_percent=swap_percent,
        )
