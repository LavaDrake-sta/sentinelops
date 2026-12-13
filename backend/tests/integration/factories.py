"""Payload builders shaped exactly like what the real agent sends."""

from datetime import UTC, datetime, timedelta
from typing import Any

BOOT = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def agent_info(machine_id: str | None = "machine-aaaa-0001", **overrides: Any) -> dict[str, Any]:
    info = {
        "agent_version": "0.2.0",
        "hostname": "web-1.internal",
        "platform": "Linux",
        "platform_release": "6.8.0-1012-aws",
        "boot_time": BOOT.isoformat(),
        "machine_id": machine_id,
    }
    info.update(overrides)
    return info


def snapshot(
    at: datetime,
    *,
    cpu: float = 12.5,
    memory: float = 40.0,
    disk: float = 55.0,
    sent: float = 1000.0,
    nginx_active: bool = True,
    top_processes: list[dict[str, Any]] | None = None,
    security: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        **({"security": security} if security is not None else {}),
        "collected_at": at.isoformat(),
        "uptime_seconds": max(int((at - BOOT).total_seconds()), 0),
        "cpu": {
            "percent": cpu,
            "per_core": [cpu, cpu],
            "core_count": 2,
            "load_1m": 0.2,
            "load_5m": 0.1,
            "load_15m": 0.05,
        },
        "memory": {
            "total_bytes": 1_000_000_000,
            "used_bytes": int(memory * 10_000_000),
            "available_bytes": 1_000_000_000 - int(memory * 10_000_000),
            "percent": memory,
            "swap_total_bytes": None,
            "swap_used_bytes": None,
            "swap_percent": None,
        },
        "disks": [
            {
                "mountpoint": "/",
                "device": "/dev/nvme0n1p1",
                "fstype": "ext4",
                "total_bytes": 8_000_000_000,
                "used_bytes": int(disk * 80_000_000),
                "free_bytes": 8_000_000_000 - int(disk * 80_000_000),
                "percent": disk,
            },
        ],
        "network": [
            {
                "interface": "ens5",
                "bytes_sent_per_sec": sent,
                "bytes_recv_per_sec": sent * 2,
                "packets_sent_per_sec": 10,
                "packets_recv_per_sec": 20,
                "errors_in": 0,
                "errors_out": 0,
                "drops_in": 0,
                "drops_out": 0,
            },
        ],
        "processes": [
            {
                "name": "nginx",
                "running": True,
                "instance_count": 3,
                "cpu_percent": 1.5,
                "memory_rss_bytes": 12_000_000,
            },
        ],
        "services": [
            {
                "name": "nginx.service",
                "load_state": "loaded",
                "active_state": "active" if nginx_active else "failed",
                "sub_state": "running" if nginx_active else "failed",
            },
        ],
        "top_processes": top_processes
        if top_processes is not None
        else [
            {
                "pid": 4242,
                "name": "python3",
                "username": "app",
                "status": "running",
                "cpu_percent": cpu * 0.8,
                "memory_rss_bytes": 300_000_000,
                "threads": 8,
                "started_at": BOOT.timestamp(),
            }
        ],
        "collector_errors": [],
    }


def metrics_batch(
    times: list[datetime], machine_id: str | None = "machine-aaaa-0001", **snap_kw: Any
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "agent": agent_info(machine_id),
        "snapshots": [snapshot(t, **snap_kw) for t in times],
    }


def every_15s(start: datetime, count: int) -> list[datetime]:
    return [start + timedelta(seconds=15 * i) for i in range(count)]


def log_entry(
    key: str,
    *,
    level: str = "error",
    message: str = "upstream timed out",
    source: str = "journald",
    source_name: str = "nginx.service",
    at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "source": source,
        "source_name": source_name,
        "level": level,
        "message": message,
        "logged_at": (at or datetime.now(UTC)).isoformat(),
        "dedup_key": f"key-{key}-0000",
    }
