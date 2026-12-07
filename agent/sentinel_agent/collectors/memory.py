from types import ModuleType

import psutil

from sentinel_agent.schemas import MemoryMetrics


class MemoryCollector:
    name = "memory"

    def __init__(self, ps: ModuleType = psutil) -> None:
        self._ps = ps

    def collect(self) -> MemoryMetrics:
        vm = self._ps.virtual_memory()
        swap = self._ps.swap_memory()
        return MemoryMetrics(
            total_bytes=vm.total,
            # "used" differs by OS; total - available is the portable, meaningful number.
            used_bytes=max(vm.total - vm.available, 0),
            available_bytes=vm.available,
            percent=round(vm.percent, 2),
            swap_total_bytes=swap.total,
            swap_used_bytes=swap.used,
            swap_percent=round(swap.percent, 2),
        )
