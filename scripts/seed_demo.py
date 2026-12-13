#!/usr/bin/env python3
"""Fill a running SentinelOps with a small, realistic-looking demo fleet.

Creates two groups and five servers, back-fills 24 hours of metrics and a handful of
log lines through the real agent API, then keeps "live" servers reporting so the
dashboard updates in real time. One server stops reporting (it turns offline after the
heartbeat timeout) and one never gets an agent (it stays "waiting for agent").

Recovery demo: the web servers' agents offer restarts of nginx and shop-api. Once live,
shop-api on web-2 fails; restart it from the dashboard and the simulated agent answers
like the real one (systemctl restart, then is-active), and the service comes back.

Standard library only, so it runs anywhere Python 3.10+ does:

    python scripts/seed_demo.py --api http://127.0.0.1:8080 --live-for 600

Re-running is safe: existing groups and servers are reused by name.
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import os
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
# What the simulated agents' local allowlists offer (agent >= 0.5, --allow-restart).
RECOVERY_OFFERS = {
    "web": {
        "restart_service": ["nginx.service", "shop-api.service"],
        "health_check": ["nginx.service", "shop-api.service"],
    },
}
# (server, unit) that is down right now; a restart from the dashboard brings it back.
DOWN: set[tuple[str, str]] = set()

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
    """JSON over HTTP with a cookie jar: the session cookie from /auth/login is kept."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def login(self, email: str, password: str) -> None:
        self.call("POST", "/v1/auth/login", {"email": email, "password": password})

    def call(self, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + "/api" + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        req.add_header("X-Requested-With", "SentinelOps")  # the dashboard's CSRF header
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with self.opener.open(req, timeout=30) as resp:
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


# One login that stays open for the whole demo (a real session has a fixed start time).
SESSION_START = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=12)
KEYS_BEFORE = hashlib.sha256(b"ssh-ed25519 AAAA ops").hexdigest()
KEYS_AFTER = hashlib.sha256(b"ssh-ed25519 AAAA ops\nssh-rsa BBBB unknown").hexdigest()
PORTS = {"web": [22, 80, 443, 9100], "db": [22, 5432, 6432, 9100], "cache": [22, 6379]}


def security_state(spec: dict[str, Any], t: datetime, *, changed: bool = False) -> dict[str, Any]:
    """Sessions, listening ports and watched files. `changed` = the demo intrusion."""
    ports = list(PORTS.get(spec["role"], [22]))
    if changed and spec["name"] == "web-2":
        ports.append(4444)  # someone started a listener
    keys = KEYS_AFTER if changed and spec["name"] == "web-1" else KEYS_BEFORE
    sessions = (
        [{"user": "ec2-user", "terminal": "pts/0", "host": "198.51.100.4",
          "started_at": SESSION_START.isoformat()}]
        if spec["name"] == "payments-db"
        else []
    )
    return {
        "sessions": sessions,
        "listening": [
            {"protocol": "tcp", "address": "0.0.0.0", "port": p, "pid": None,
             "process": "nc" if p == 4444 else None}
            for p in ports
        ],
        "files": [
            {"path": "/etc/passwd", "status": "ok", "sha256": "1" * 64, "size_bytes": 1612},
            {"path": "/etc/shadow", "status": "ok", "sha256": "2" * 64, "size_bytes": 812},
            {"path": "/etc/ssh/sshd_config", "status": "ok", "sha256": "3" * 64, "size_bytes": 3289},
            {"path": "/home/ec2-user/.ssh/authorized_keys", "status": "ok", "sha256": keys,
             "size_bytes": 98 if keys == KEYS_BEFORE else 512},
        ],
    }


def brute_force(t: datetime) -> list[dict[str, Any]]:
    """Failed SSH logins from documentation-range addresses, plus a sudo and a login."""
    events = []
    for i, (ip, user) in enumerate(
        [("203.0.113.7", u) for u in ["root", "admin", "ubuntu", "oracle"] * 4]
        + [("198.51.100.23", "root")] * 4
    ):
        events.append({
            "kind": "login_failed" if user in ("root", "ec2-user") else "invalid_user",
            "occurred_at": (t - timedelta(seconds=7 * i)).isoformat(),
            "user": user,
            "source_ip": ip,
            "message": f"Failed password for {'' if user == 'root' else 'invalid user '}{user} "
                       f"from {ip} port {40000 + i} ssh2",
            "dedup_key": hashlib.sha256(f"demo-bf-{ip}-{i}-{t.date()}".encode()).hexdigest()[:40],
        })
    events.append({
        "kind": "login_succeeded", "occurred_at": (t - timedelta(minutes=12)).isoformat(),
        "user": "ec2-user", "source_ip": "198.51.100.4",
        "message": "Accepted publickey for ec2-user from 198.51.100.4 port 61000 ssh2",
        "dedup_key": hashlib.sha256(f"demo-ok-{t.date()}".encode()).hexdigest()[:40],
    })
    events.append({
        "kind": "sudo", "occurred_at": (t - timedelta(minutes=10)).isoformat(),
        "user": "ec2-user", "source_ip": None,
        "message": "ec2-user : TTY=pts/0 ; PWD=/home/ec2-user ; USER=root ; COMMAND=/usr/bin/systemctl restart pgbouncer",
        "detail": {"as_user": "root", "command": "/usr/bin/systemctl restart pgbouncer"},
        "dedup_key": hashlib.sha256(f"demo-sudo-{t.date()}".encode()).hexdigest()[:40],
    })
    return events


def snapshot(spec: dict[str, Any], t: datetime, rnd: random.Random, boot: datetime,
             *, changed: bool = False) -> dict[str, Any]:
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
            {"name": n, "load_state": "loaded", "active_state": a, "sub_state": s}
            if (spec["name"], n) not in DOWN
            else {"name": n, "load_state": "loaded", "active_state": "failed", "sub_state": "failed"}
            for n, a, s in SERVICES.get(role, [])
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
        "security": security_state(spec, t, changed=changed),
        "collector_errors": [],
    }


# What each simulated agent says it watches (agent >= 0.6), and one that lost data
# during an earlier outage, so the Agents page has something to point at.
LOG_FILES = {"web": ["/var/log/nginx/error.log", "/srv/shop-api/app.log"], "db": ["/var/log/postgresql/postgresql-16-main.log"]}
WATCHED_FILES = [
    "/etc/passwd",
    "/etc/shadow",
    "/etc/group",
    "/etc/sudoers",
    "/etc/ssh/sshd_config",
    "/root/.ssh/authorized_keys",
    "/home/*/.ssh/authorized_keys",
]
DROPPED = {"payments-db": 37}


def agent_info(spec: dict[str, Any], boot: datetime) -> dict[str, Any]:
    role = spec["role"]
    return {
        "agent_version": "0.6.0",
        "scope": {
            "interval_seconds": 10,
            "services": [name for name, _, _ in SERVICES.get(role, [])],
            "processes": [name for name, _, _ in PROCESSES.get(role, [])],
            "journald": True,
            "log_files": LOG_FILES.get(role, []),
            "security": True,
            "auth_events": True,
            "watched_files": WATCHED_FILES,
        },
        "delivery": {
            "buffered_snapshots": 0,
            "dropped_snapshots": DROPPED.get(spec["name"], 0),
            "buffered_logs": 0,
            "dropped_logs": 0,
        },
        "recovery": RECOVERY_OFFERS.get(spec["role"]),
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


def answer_recovery(api: Api, spec: dict[str, Any], token: str) -> None:
    """Act like agent 0.5: take at most one action, run it, report the result."""
    for command in api.call("POST", "/agent/v1/recovery/claim", None, token)["commands"]:
        started = datetime.now(UTC)
        unit = command["target"]
        if command["action_type"] == "restart_service":
            DOWN.discard((spec["name"], unit))
            output = f"$ systemctl restart {unit}\nexit code 0\n{unit} is now active"
            result = {"succeeded": True, "exit_code": 0, "output": output}
        else:
            state = "failed" if (spec["name"], unit) in DOWN else "active"
            output = f"ActiveState={state}\nSubState={'failed' if state == 'failed' else 'running'}\nMainPID=1042\nNRestarts=0"
            result = {"succeeded": state == "active", "exit_code": 0, "output": output}
        time.sleep(1.5)  # a restart takes a moment
        result |= {"started_at": started.isoformat(), "finished_at": datetime.now(UTC).isoformat()}
        api.call("POST", f"/agent/v1/recovery/{command['id']}/result", result, token)
        print(f"{spec['name']}: ran {command['action_type']} {unit}")


def allow_recovery(api: Api, server_id: str) -> None:
    targets = [
        {"action_type": "restart_service", "target": "nginx.service"},
        {"action_type": "restart_service", "target": "shop-api.service"},
        {"action_type": "health_check", "target": "nginx.service"},
    ]
    api.call("PUT", f"/v1/servers/{server_id}/recovery", {"enabled": True, "targets": targets})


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
    parser.add_argument("--email", default=os.environ.get("SENTINELOPS_EMAIL", "admin@example.com"))
    parser.add_argument(
        "--password",
        default=os.environ.get("SENTINELOPS_PASSWORD", os.environ.get("BOOTSTRAP_ADMIN_PASSWORD")),
        help="admin password (or SENTINELOPS_PASSWORD)",
    )
    args = parser.parse_args()
    if not args.password:
        raise SystemExit("Set SENTINELOPS_PASSWORD (an admin's password) or pass --password")

    api = Api(args.api)
    api.wait_ready()
    api.login(args.email, args.password)
    rnd = random.Random(7)
    now = datetime.now(UTC).replace(microsecond=0)
    boot = now - timedelta(days=12, hours=5)

    group_ids = {g["name"]: ensure_group(api, g) for g in GROUPS}
    tokens: dict[str, str] = {}
    server_ids: dict[str, str] = {}
    for spec in SERVERS:
        server_id = ensure_server(api, spec, group_ids)
        server_ids[spec["name"]] = server_id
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

    # Recovery: the live web servers allow restarts (their agents offer them already).
    # One read-only check on web-1 gives the history a first, harmless entry.
    for spec in SERVERS:
        if spec["live"] and spec["role"] in RECOVERY_OFFERS:
            allow_recovery(api, server_ids[spec["name"]])
    api.call(
        "POST",
        f"/v1/servers/{server_ids['web-1']}/recovery/actions",
        {"action_type": "health_check", "target": "nginx.service"},
    )
    answer_recovery(api, SERVERS[0], tokens["web-1"])
    DOWN.add(("web-2", "shop-api.service"))
    print("recovery: restarts allowed on web-1 and web-2; shop-api on web-2 is now failing")

    live = [s for s in SERVERS if s["live"]]
    deadline = time.monotonic() + args.live_for
    tick = 0
    while time.monotonic() < deadline:
        time.sleep(10)
        tick += 1
        t = datetime.now(UTC).replace(microsecond=0)
        for spec in live:
            # From the second live report on, the demo "intrusion" is visible.
            snap = snapshot(spec, t, rnd, boot, changed=tick >= 2)
            send_metrics(api, spec, tokens[spec["name"]], [snap], boot)
            if spec["role"] in RECOVERY_OFFERS:
                answer_recovery(api, spec, tokens[spec["name"]])
        if tick == 2:
            api.call("POST", "/agent/v1/security-events", {"events": brute_force(t)}, tokens["web-1"])
            print("demo security events sent (brute force on web-1, port 4444 on web-2, keys on web-1)")
    print("done")


if __name__ == "__main__":
    main()
