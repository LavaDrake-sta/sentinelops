#!/usr/bin/env python3
"""Fill a running SentinelOps with a small, realistic-looking demo fleet.

Creates two groups and five servers, back-fills 24 hours of metrics and a handful of
log lines through the real agent API, then keeps "live" servers reporting so the
dashboard updates in real time. One server stops reporting (it turns offline after the
heartbeat timeout) and one never gets an agent (it stays "waiting for agent").

Standard library only, so it runs anywhere Python 3.10+ does:

    python scripts/seed_demo.py --api http://127.0.0.1:8080 --live-for 600

Re-running is safe: existing groups and servers are reused by name.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any

GIB = 1024**3

GROUPS = [
    {"name": "shop-web", "description": "Storefront web servers", "min_healthy_servers": 2},
    {"name": "payments", "description": "Payment API and its database", "min_healthy_servers": None},
]

# name, group, role, base cpu %, memory GiB, disk used %, live?, services, processes
SERVERS: list[dict[str, Any]] = [
    {"name": "web-1", "group": "shop-web", "role": "web", "cpu": 34, "mem": 4, "disk": 41, "live": True},
    {"name": "web-2", "group": "shop-web", "role": "web", "cpu": 29, "mem": 4, "disk": 38, "live": True},
    {"name": "web-3", "group": "shop-web", "role": "web", "cpu": 31, "mem": 4, "disk": 44, "live": False},
    {"name": "payments-db", "group": "payments", "role": "db", "cpu": 18, "mem": 16, "disk": 86, "live": True},
    {"name": "cache-1", "group": None, "role": "cache", "cpu": 0, "mem": 2, "disk": 10, "live": None},
]

SERVICES = {
    "web": [("nginx.service", "active", "running"), ("shop-api.service", "active", "running")],
    "db": [("postgresql.service", "active", "running"), ("pgbouncer.service", "active", "running")],
}
PROCESSES = {"web": [("nginx", 5, 0.12), ("gunicorn", 9, 0.9)], "db": [("postgres", 14, 6.0)]}

# name, user, share of the server's CPU, memory GiB, threads
TOP = {
    "web": [
        ("gunicorn", "shop", 0.55, 1.1, 9),
        ("nginx", "www-data", 0.12, 0.08, 5),
        ("node_exporter", "nobody", 0.02, 0.03, 6),
        ("sentinel-agent", "sentinel-agent", 0.01, 0.05, 2),
    ],
    "db": [
        ("postgres", "postgres", 0.7, 6.0, 14),
        ("pgbouncer", "postgres", 0.05, 0.02, 1),
        ("sentinel-agent", "sentinel-agent", 0.01, 0.05, 2),
    ],
}

LOGS = {
    "web": [
        ("journald", "nginx.service", "warning", "upstream response is buffered to a temporary file"),
        ("file", "/var/log/shop/app.log", "error", "PaymentGatewayTimeout: no response from payments API after 5.0s"),
        ("file", "/var/log/shop/app.log", "warning", "slow query: SELECT * FROM orders WHERE ... took 1.8s"),
        ("journald", "shop-api.service", "error", "שגיאה בחיבור למסד הנתונים: connection refused"),
        ("agent", "sentinel_agent", "warning", "metrics batch failed (503), retrying in 4.1s"),
    ],
    "db": [
        ("journald", "postgresql.service", "warning", "checkpoints are occurring too frequently (24 seconds apart)"),
        ("journald", "postgresql.service", "error", "could not extend file: No space left on device"),
        ("journald", "pgbouncer.service", "critical", "pooler error: no more connections allowed (max_client_conn)"),
    ],
}


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + "/api" + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{method} {path} -> {exc.code}: {exc.read().decode(errors='replace')}") from exc
        return json.loads(raw) if raw else None

    def wait_ready(self, seconds: float = 120) -> None:
        deadline = time.monotonic() + seconds
        while True:
            try:
                self.call("GET", "/ready")
                return
            except (SystemExit, OSError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(2)


def wave(t: datetime, base: float, spread: float, rnd: random.Random) -> float:
    """Daily load curve (busy afternoons, quiet nights) plus noise, clamped to 0-100."""
    hour = t.hour + t.minute / 60
    daily = math.sin((hour - 9) / 24 * 2 * math.pi)
    return max(0.5, min(99.5, base + spread * daily + rnd.gauss(0, spread / 4)))


def snapshot(spec: dict[str, Any], t: datetime, rnd: random.Random, boot: datetime) -> dict[str, Any]:
    cpu = wave(t, spec["cpu"], spec["cpu"] * 0.5, rnd)
    mem_total = spec["mem"] * GIB
    mem_pct = min(97.0, 45 + cpu * 0.6 + rnd.gauss(0, 1.5))
    disk_total = 80 * GIB
    disk_pct = spec["disk"] + (t - boot).total_seconds() / 86_400 * 0.4
    net = cpu * 120_000 * (1 + rnd.random() * 0.3)
    role = spec["role"]
    return {
        "collected_at": t.isoformat(),
        "uptime_seconds": int((t - boot).total_seconds()),
        "cpu": {
            "percent": round(cpu, 1),
            "per_core": [round(max(0.0, min(100.0, cpu + rnd.gauss(0, 6))), 1) for _ in range(2)],
            "core_count": 2,
            "load_1m": round(cpu / 50, 2),
            "load_5m": round(cpu / 55, 2),
            "load_15m": round(cpu / 60, 2),
        },
        "memory": {
            "total_bytes": mem_total,
            "used_bytes": int(mem_total * mem_pct / 100),
            "available_bytes": int(mem_total * (100 - mem_pct) / 100),
            "percent": round(mem_pct, 1),
            "swap_total_bytes": 0,
            "swap_used_bytes": 0,
            "swap_percent": 0.0,
        },
        "disks": [
            {
                "mountpoint": "/",
                "device": "/dev/nvme0n1p1",
                "fstype": "xfs",
                "total_bytes": disk_total,
                "used_bytes": int(disk_total * disk_pct / 100),
                "free_bytes": int(disk_total * (100 - disk_pct) / 100),
                "percent": round(disk_pct, 1),
            }
        ],
        "network": [
            {
                "interface": "ens5",
                "bytes_sent_per_sec": round(net * 1.6, 1),
                "bytes_recv_per_sec": round(net, 1),
                "packets_sent_per_sec": round(net / 900, 1),
                "packets_recv_per_sec": round(net / 700, 1),
                "errors_in": 0,
                "errors_out": 0,
                "drops_in": 0,
                "drops_out": 0,
            }
        ],
        "processes": [
            {
                "name": name,
                "running": True,
                "instance_count": count,
                "cpu_percent": round(cpu * 0.4, 1),
                "memory_rss_bytes": int(gib * GIB),
            }
            for name, count, gib in PROCESSES.get(role, [])
        ],
        "services": [
            {"name": n, "load_state": "loaded", "active_state": a, "sub_state": s} for n, a, s in SERVICES.get(role, [])
        ],
        "top_processes": [
            {
                "pid": 1000 + i,
                "name": name,
                "username": user,
                "status": "running",
                "cpu_percent": round(min(99.0, cpu * share), 1),
                "memory_rss_bytes": int(gib * GIB),
                "threads": threads,
                "started_at": boot.timestamp(),
            }
            for i, (name, user, share, gib, threads) in enumerate(TOP.get(role, []))
        ],
        "collector_errors": [],
    }


def agent_info(spec: dict[str, Any], boot: datetime) -> dict[str, Any]:
    return {
        "agent_version": "0.2.0",
        "hostname": f"ip-10-0-1-{10 + SERVERS.index(spec)}",
        "platform": "Linux",
        "platform_release": "6.1.115-126.197.amzn2023.x86_64",
        "boot_time": boot.isoformat(),
        "machine_id": hashlib.sha256(spec["name"].encode()).hexdigest()[:32],
    }


def send_metrics(api: Api, spec: dict[str, Any], token: str, snaps: list[dict[str, Any]], boot: datetime) -> None:
    for i in range(0, len(snaps), 500):
        body = {"schema_version": 1, "agent": agent_info(spec, boot), "snapshots": snaps[i : i + 500]}
        api.call("POST", "/agent/v1/metrics", body, token)


def ensure_group(api: Api, group: dict[str, Any]) -> str:
    for existing in api.call("GET", "/v1/server-groups"):
        if existing["name"] == group["name"]:
            return str(existing["id"])
    body = {k: v for k, v in group.items() if v is not None}
    return str(api.call("POST", "/v1/server-groups", body)["id"])


def ensure_server(api: Api, spec: dict[str, Any], group_ids: dict[str, str]) -> str:
    for existing in api.call("GET", "/v1/servers?limit=200")["items"]:
        if existing["name"] == spec["name"]:
            return str(existing["id"])
    body = {
        "name": spec["name"],
        "group_id": group_ids.get(spec["group"]) if spec["group"] else None,
        "environment": "production",
        "labels": {"role": spec["role"], "region": "il-central-1"},
    }
    return str(api.call("POST", "/v1/servers", body)["id"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://127.0.0.1:8080", help="dashboard/API base URL")
    parser.add_argument("--hours", type=int, default=24, help="hours of history to back-fill")
    parser.add_argument("--live-for", type=int, default=0, help="keep live servers reporting for N seconds")
    args = parser.parse_args()

    api = Api(args.api)
    api.wait_ready()
    rnd = random.Random(7)
    now = datetime.now(UTC).replace(microsecond=0)
    boot = now - timedelta(days=12, hours=5)

    group_ids = {g["name"]: ensure_group(api, g) for g in GROUPS}
    tokens: dict[str, str] = {}
    for spec in SERVERS:
        server_id = ensure_server(api, spec, group_ids)
        if spec["live"] is None:
            print(f"{spec['name']}: created, no agent (stays 'waiting for agent')")
            continue
        tokens[spec["name"]] = api.call("POST", f"/v1/servers/{server_id}/agent-token")["token"]
        # The server that "goes down" stopped reporting 20 minutes ago.
        end = now if spec["live"] else now - timedelta(minutes=20)
        times = [end - timedelta(minutes=2 * i) for i in range(args.hours * 30, -1, -1)]
        send_metrics(api, spec, tokens[spec["name"]], [snapshot(spec, t, rnd, boot) for t in times], boot)
        entries = []
        for i, (source, name, level, message) in enumerate(LOGS.get(spec["role"], []) * 3):
            at = end - timedelta(minutes=17 * i + rnd.randint(0, 9))
            key = hashlib.sha256(f"{spec['name']}|{i}|{message}".encode()).hexdigest()[:32]
            entries.append(
                {"source": source, "source_name": name, "level": level, "message": message,
                 "logged_at": at.isoformat(), "dedup_key": key}
            )
        if entries:
            api.call("POST", "/agent/v1/logs", {"entries": entries}, tokens[spec["name"]])
        print(f"{spec['name']}: {len(times)} snapshots, {len(entries)} log lines")

    live = [s for s in SERVERS if s["live"]]
    deadline = time.monotonic() + args.live_for
    while time.monotonic() < deadline:
        time.sleep(10)
        t = datetime.now(UTC).replace(microsecond=0)
        for spec in live:
            send_metrics(api, spec, tokens[spec["name"]], [snapshot(spec, t, rnd, boot)], boot)
    print("done")


if __name__ == "__main__":
    main()
