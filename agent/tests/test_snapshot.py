import json
from typing import Any

import psutil

from sentinel_agent.config import CollectionConfig
from sentinel_agent.schemas import MetricsBatch
from sentinel_agent.snapshot import SnapshotCollector, build_agent_info


def test_real_snapshot_on_this_machine_is_valid_and_serializable() -> None:
    collector = SnapshotCollector(CollectionConfig(), systemd_running=lambda: False)

    snapshot = collector.collect()
    batch = MetricsBatch(agent=build_agent_info(), snapshots=[snapshot])
    round_trip = MetricsBatch.model_validate(json.loads(batch.model_dump_json()))

    assert snapshot.collector_errors == []
    assert snapshot.cpu is not None and snapshot.cpu.core_count >= 1
    assert snapshot.memory is not None and snapshot.memory.total_bytes > 0
    assert snapshot.disks, "expected at least one real filesystem"
    assert snapshot.uptime_seconds > 0
    assert round_trip == batch


class BrokenMemoryPsutil:
    """Real psutil, except virtual_memory() fails."""

    def __getattr__(self, name: str) -> Any:
        if name == "virtual_memory":
            raise_permission = _raise
            return raise_permission
        return getattr(psutil, name)


def _raise() -> None:
    raise PermissionError("no access to /proc/meminfo")


def test_one_failing_collector_does_not_lose_the_snapshot() -> None:
    collector = SnapshotCollector(
        CollectionConfig(),
        ps=BrokenMemoryPsutil(),  # type: ignore[arg-type]
        systemd_running=lambda: False,
    )

    snapshot = collector.collect()

    assert snapshot.memory is None
    assert snapshot.collector_errors == ["memory"]
    assert snapshot.cpu is not None
    assert snapshot.disks
