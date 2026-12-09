"""`sentinel-agent enroll`: trade a group join token for this machine's own token.

    sentinel-agent enroll --api-url https://ops.example.com \\
        --join-token sk_join_... --token-file /etc/sentinelops/agent.token

The join token can be shared (e.g. baked into a cloud-init script for an auto-scaling
group); the token this returns belongs to this machine only and is written to a file
readable by its owner only.
"""

import argparse
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from sentinel_agent import __version__
from sentinel_agent.identity import read_machine_id
from sentinel_agent.transport import _error_detail

ENROLL_PATH = "/api/agent/v1/enroll"


class EnrollmentError(RuntimeError):
    pass


def enroll(
    api_url: str,
    join_token: str,
    *,
    hostname: str | None = None,
    machine_id: str | None = None,
    platform_name: str | None = None,
    timeout: float = 15,
    ca_bundle: Path | None = None,
) -> dict[str, Any]:
    machine_id = machine_id or read_machine_id()
    if not machine_id:
        raise EnrollmentError("could not determine a machine id (/etc/machine-id missing?)")
    if not (
        api_url.startswith("https://")
        or api_url.startswith(("http://localhost", "http://127.0.0.1"))
    ):
        raise EnrollmentError("api url must use https")
    body = json.dumps(
        {
            "join_token": join_token,
            "hostname": hostname or socket.gethostname(),
            "machine_id": machine_id,
            "platform": platform_name or sys.platform,
        }
    ).encode()
    request = urllib.request.Request(  # noqa: S310 - scheme checked above
        api_url.rstrip("/") + ENROLL_PATH,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"sentinelops-agent/{__version__}",
        },
    )
    context = ssl.create_default_context(cafile=str(ca_bundle) if ca_bundle else None)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:  # noqa: S310
            result: dict[str, Any] = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise EnrollmentError(
            f"enrollment refused: HTTP {exc.code} {_error_detail(exc.read())}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise EnrollmentError(f"cannot reach {api_url}: {getattr(exc, 'reason', exc)}") from exc
    return result


def write_token_file(path: Path, token: str) -> None:
    """Create the file with owner-only permissions from the start (no window in which
    another user could read it)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="sentinel-agent enroll")
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--join-token", required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--hostname")
    parser.add_argument("--ca-bundle", type=Path)
    args = parser.parse_args(argv)
    try:
        result = enroll(
            args.api_url, args.join_token, hostname=args.hostname, ca_bundle=args.ca_bundle
        )
        write_token_file(args.token_file, result["agent_token"])
    except (EnrollmentError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"enrolled as server '{result['server_name']}' ({result['server_id']})")
    return 0
