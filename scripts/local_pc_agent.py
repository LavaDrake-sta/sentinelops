#!/usr/bin/env python3
"""Monitor *this* computer with the real agent, against a local SentinelOps.

Registers the machine as a server (reused by name on later runs), issues a fresh agent
token and runs the agent in the foreground until Ctrl+C. Useful to check the dashboard
against Task Manager / htop side by side.

    python scripts/local_pc_agent.py --api http://127.0.0.1:8080

Run it with the Python that has the agent installed (agent/.venv).
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import platform
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(api: str, method: str, path: str, body: Any = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(api + "/api" + path, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    req.add_header("X-Requested-With", "SentinelOps")
    with _opener.open(req, timeout=15) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://127.0.0.1:8080")
    parser.add_argument("--name", default=socket.gethostname().lower())
    parser.add_argument("--interval", default="5", help="seconds between snapshots")
    parser.add_argument("--email", default=os.environ.get("SENTINELOPS_EMAIL", "admin@example.com"))
    parser.add_argument(
        "--password",
        default=os.environ.get("SENTINELOPS_PASSWORD", os.environ.get("BOOTSTRAP_ADMIN_PASSWORD")),
    )
    args = parser.parse_args()
    api = args.api.rstrip("/")
    if not args.password:
        print("Set SENTINELOPS_PASSWORD (an admin's password) or pass --password", file=sys.stderr)
        return 2
    call(api, "POST", "/v1/auth/login", {"email": args.email, "password": args.password})

    server = next((s for s in call(api, "GET", "/v1/servers?limit=200")["items"] if s["name"] == args.name), None)
    if server is None:
        server = call(
            api,
            "POST",
            "/v1/servers",
            {"name": args.name, "environment": "development", "labels": {"role": "workstation"}},
        )
    token = call(api, "POST", f"/v1/servers/{server['id']}/agent-token")["token"]

    state_dir = ROOT / "agent" / ".local-state"
    state_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "SENTINEL_AGENT_API_URL": api,
        "SENTINEL_AGENT_TOKEN": token,
        "SENTINEL_AGENT_ALLOW_INSECURE_HTTP": "true",
        "SENTINEL_AGENT_INTERVAL_SECONDS": args.interval,
        "SENTINEL_AGENT_STATE_DIR": str(state_dir),
        # No journald on Windows/macOS; on Linux this would ship the system journal.
        "SENTINEL_AGENT_JOURNALD": "true" if platform.system() == "Linux" else "false",
    }
    print(f"Monitoring this computer as '{args.name}': {api}/servers/{server['id']}")
    print("Compare with Task Manager. Press Ctrl+C to stop the agent.\n")
    try:
        return subprocess.call([sys.executable, "-m", "sentinel_agent"], env=env, cwd=ROOT / "agent")
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
