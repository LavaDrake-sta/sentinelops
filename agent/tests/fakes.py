"""Test doubles: a scriptable fake `psutil`, a manual clock, and snapshot factories."""

from collections import namedtuple
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sentinel_agent.schemas import AgentInfo, Snapshot

NetIO = namedtuple(
    "NetIO",
    "bytes_sent bytes_recv packets_sent packets_recv errin errout dropin dropout",
)
Partition = namedtuple("Partition", "device mountpoint fstype opts")
Usage = namedtuple("Usage", "total used free percent")


def netio(sent: int, recv: int, *, errin: int = 0) -> NetIO:
    return NetIO(sent, recv, sent // 100, recv // 100, errin, 0, 0, 0)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakePsutil:
    """Only what the collectors touch. Attributes are set per test."""

    def __init__(self) -> None:
        self.net_readings: Iterator[dict[str, NetIO]] = iter([])
        self.partitions: list[Partition] = []
        self.usages: dict[str, Usage | Exception] = {}

    def net_io_counters(self, pernic: bool = True) -> dict[str, NetIO]:
        return next(self.net_readings)

    def disk_partitions(self, all: bool = False) -> list[Partition]:
        return self.partitions

    def disk_usage(self, mountpoint: str) -> Usage:
        result = self.usages[mountpoint]
        if isinstance(result, Exception):
            raise result
        return result

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(name)


def make_snapshot(minute: int = 0) -> Snapshot:
    return Snapshot(
        collected_at=datetime(2026, 1, 1, 12, minute, tzinfo=UTC),
        uptime_seconds=100 + minute,
        cpu=None,
        memory=None,
        disks=[],
        network=[],
        processes=[],
        services=[],
    )


def make_agent_info() -> AgentInfo:
    return AgentInfo(
        agent_version="test",
        hostname="web-01",
        platform="Linux",
        platform_release="6.8",
        boot_time=datetime(2026, 1, 1, tzinfo=UTC),
    )
