"""Logins and sudo from the system journal (sshd, sudo).

These lines are logged at *info* priority, so the warning-and-up log shipper never sees
them; this reader follows its own journal cursor and turns the lines it understands
into structured events. Unknown lines are ignored, never guessed at.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from sentinel_agent.collectors.services import Runner, run_command, systemd_is_running
from sentinel_agent.runtime import StateStore
from sentinel_agent.schemas import SecurityEvent

CURSOR_KEY = "security_journal_cursor"
INITIAL_LINES = 200
# Newer OpenSSH logs from "sshd-session"; older from "sshd".
IDENTIFIERS = ("sshd", "sshd-session", "sudo")

_IP = r"(?P<ip>[0-9a-fA-F.:]+)"
SSH_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "login_failed",
        re.compile(
            rf"^Failed (?P<method>\S+) for (?:invalid user )?(?P<user>\S+) from {_IP} port \d+"
        ),
    ),
    ("invalid_user", re.compile(rf"^Invalid user (?P<user>\S*) from {_IP} port \d+")),
    (
        "login_succeeded",
        re.compile(rf"^Accepted (?P<method>\S+) for (?P<user>\S+) from {_IP} port \d+"),
    ),
]
SUDO_OK = re.compile(
    r"^\s*(?P<user>\S+) : (?:TTY=\S+ ; )?PWD=\S.* ; USER=(?P<target>\S+) ; COMMAND=(?P<command>.+)$"
)
SUDO_FAILED = re.compile(r"^\s*(?P<user>\S+) : (?P<count>\d+) incorrect password attempts?")


def _message(value: Any) -> str:
    if isinstance(value, list):
        return bytes(value).decode("utf-8", errors="replace")
    return str(value or "")


def parse_auth_entry(raw: dict[str, Any]) -> SecurityEvent | None:
    identifier = str(raw.get("SYSLOG_IDENTIFIER") or "")
    cursor = raw.get("__CURSOR")
    message = _message(raw.get("MESSAGE")).strip()
    if not cursor or not message:
        return None
    occurred_at = datetime.fromtimestamp(int(raw.get("__REALTIME_TIMESTAMP", 0)) / 1_000_000, UTC)
    key = hashlib.sha256(f"security:{cursor}".encode()).hexdigest()[:40]

    if identifier.startswith("sshd"):
        for kind, pattern in SSH_PATTERNS:
            match = pattern.match(message)
            if match:
                detail = {"method": match["method"]} if "method" in match.groupdict() else {}
                return SecurityEvent(
                    kind=kind,
                    occurred_at=occurred_at,
                    user=match["user"] or None,
                    source_ip=match["ip"],
                    message=message[:2000],
                    detail=detail,
                    dedup_key=key,
                )
        return None

    if identifier == "sudo":
        ok = SUDO_OK.match(message)
        if ok:
            return SecurityEvent(
                kind="sudo",
                occurred_at=occurred_at,
                user=ok["user"],
                source_ip=None,
                message=message[:2000],
                detail={"as_user": ok["target"], "command": ok["command"][:500]},
                dedup_key=key,
            )
        failed = SUDO_FAILED.match(message)
        if failed:
            return SecurityEvent(
                kind="sudo_failed",
                occurred_at=occurred_at,
                user=failed["user"],
                source_ip=None,
                message=message[:2000],
                detail={"attempts": failed["count"]},
                dedup_key=key,
            )
    return None


class AuthEventCollector:
    name = "auth_events"

    def __init__(
        self,
        state: StateStore,
        *,
        runner: Runner = run_command,
        journalctl_path: str | None = None,
        systemd_running: Callable[[], bool] = systemd_is_running,
        max_entries: int = 1000,
    ) -> None:
        self._state = state
        self._runner = runner
        self._max = max_entries
        self._journalctl = journalctl_path or shutil.which("journalctl")
        self.supported = self._journalctl is not None and systemd_running()

    def _argv(self, cursor: str | None) -> Sequence[str]:
        assert self._journalctl is not None  # noqa: S101 - checked by `supported`
        argv = [self._journalctl, "--output=json", "--no-pager"]
        for identifier in IDENTIFIERS:
            argv.append(f"--identifier={identifier}")
        argv.append(f"--after-cursor={cursor}" if cursor else f"--lines={INITIAL_LINES}")
        return argv

    def collect(self) -> list[SecurityEvent]:
        if not self.supported:
            return []
        output = self._runner(self._argv(self._state.get(CURSOR_KEY)))
        events: list[SecurityEvent] = []
        last_cursor: str | None = None
        for line in output.splitlines():
            if len(events) >= self._max:
                break
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            last_cursor = raw.get("__CURSOR") or last_cursor
            event = parse_auth_entry(raw)
            if event is not None:
                events.append(event)
        if last_cursor:
            self._state.set(CURSOR_KEY, last_cursor)
        return events
