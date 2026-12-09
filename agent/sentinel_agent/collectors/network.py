import time
from collections.abc import Callable, Iterable
from types import ModuleType
from typing import Any

import psutil

from sentinel_agent.schemas import NetworkMetrics

# Windows with a right-to-left UI language (e.g. Hebrew) prefixes interface names with
# invisible bidi control characters (U+200F ...). They break matching and display.
_BIDI_CONTROLS = dict.fromkeys(
    [0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)], None
)


def clean_interface_name(name: str) -> str:
    return name.translate(_BIDI_CONTROLS).strip()


def _rate(current: int, previous: int, elapsed: float) -> float:
    delta = current - previous
    # A negative delta means the counter wrapped or the interface was reset: report 0
    # for this interval rather than a huge bogus spike.
    return round(delta / elapsed, 2) if delta >= 0 else 0.0


class NetworkCollector:
    """Throughput per interface, as a rate over the time since the previous call.

    psutil only exposes cumulative counters, so the collector keeps the previous reading.
    An interface that appears for the first time gets a rate from the next cycle on.
    """

    name = "network"

    def __init__(
        self,
        ignored_prefixes: Iterable[str],
        ps: ModuleType = psutil,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ps = ps
        self._clock = clock
        self._ignored = tuple(ignored_prefixes)
        self._previous: dict[str, Any] = self._ps.net_io_counters(pernic=True)
        self._previous_time = self._clock()

    def collect(self) -> list[NetworkMetrics]:
        now = self._clock()
        counters: dict[str, Any] = self._ps.net_io_counters(pernic=True)
        elapsed = now - self._previous_time

        metrics: list[NetworkMetrics] = []
        if elapsed > 0:
            for nic, cur in sorted(counters.items()):
                name = clean_interface_name(nic)
                if name.startswith(self._ignored):
                    continue
                prev = self._previous.get(nic)
                if prev is None:
                    continue
                metrics.append(
                    NetworkMetrics(
                        interface=name,
                        bytes_sent_per_sec=_rate(cur.bytes_sent, prev.bytes_sent, elapsed),
                        bytes_recv_per_sec=_rate(cur.bytes_recv, prev.bytes_recv, elapsed),
                        packets_sent_per_sec=_rate(cur.packets_sent, prev.packets_sent, elapsed),
                        packets_recv_per_sec=_rate(cur.packets_recv, prev.packets_recv, elapsed),
                        errors_in=cur.errin,
                        errors_out=cur.errout,
                        drops_in=cur.dropin,
                        drops_out=cur.dropout,
                    )
                )

        self._previous = counters
        self._previous_time = now
        return metrics
