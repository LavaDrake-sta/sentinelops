"""Warnings and errors from the systemd journal.

`journalctl --output=json` gives one JSON object per line, each with a `__CURSOR`: an
opaque position in the journal. The cursor of the last shipped entry is persisted, so
after a restart the agent continues exactly where it stopped, with no gaps and no
duplicates. The first run ships the most recent entries only, not years of history.
"""

import hashlib
import json
import logging
import shutil
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from sentinel_agent.collectors.services import Runner, run_command, systemd_is_running
from sentinel_agent.runtime import StateStore
from sentinel_agent.schemas import LogEntry, LogLevel

logger = logging.getLogger(__name__)

CURSOR_KEY = "journald_cursor"
INITIAL_LINES = 100
# syslog priorities: 0 emerg, 1 alert, 2 crit, 3 err, 4 warning (5+ is not shipped)
PRIORITY_LEVELS: dict[int, LogLevel] = {
    0: "critical", 1: "critical", 2: "critical", 3: "error", 4: "warning",
}  # fmt: skip
# The agent ships its own warnings itself (source "agent"); skip them here to avoid
# duplicates and a feedback loop.
OWN_IDENTIFIERS = {"sentinel-agent", "sentinel-agent.service"}


def _message(value: Any) -> str:
    if isinstance(value, list):  # non-UTF-8 messages are sent as a byte array
        return bytes(value).decode("utf-8", errors="replace")
    return str(value or "")


def parse_entry(raw: dict[str, Any]) -> LogEntry | None:
    try:
        priority = int(raw.get("PRIORITY", 6))
    except (TypeError, ValueError):
        return None
    level = PRIORITY_LEVELS.get(priority)
    cursor = raw.get("__CURSOR")
    message = _message(raw.get("MESSAGE")).strip()
    if level is None or not cursor or not message:
        return None
    unit = raw.get("_SYSTEMD_UNIT") or raw.get("SYSLOG_IDENTIFIER")
    if raw.get("_TRANSPORT") == "kernel":
        unit = "kernel"
    unit = str(unit or "unknown")
    if unit in OWN_IDENTIFIERS or raw.get("SYSLOG_IDENTIFIER") in OWN_IDENTIFIERS:
        return None
    micros = int(raw.get("__REALTIME_TIMESTAMP", 0))
    return LogEntry(
        source="journald",
        source_name=unit,
        level=level,
        message=message,
        logged_at=datetime.fromtimestamp(micros / 1_000_000, UTC),
        dedup_key=hashlib.sha256(str(cursor).encode()).hexdigest()[:40],
    )


class JournaldCollector:
    name = "journald"

    def __init__(
        self,
        state: StateStore,
        *,
        runner: Runner = run_command,
        journalctl_path: str | None = None,
        systemd_running: Callable[[], bool] = systemd_is_running,
        max_entries: int = 500,
    ) -> None:
        self._state = state
        self._runner = runner
        self._max = max_entries
        self._journalctl = journalctl_path or shutil.which("journalctl")
        self.supported = self._journalctl is not None and systemd_running()

    def _argv(self, cursor: str | None) -> Sequence[str]:
        assert self._journalctl is not None  # noqa: S101 - checked by `supported`
        argv = [self._journalctl, "--output=json", "--priority=warning", "--no-pager"]
        if cursor:
            argv.append(f"--after-cursor={cursor}")
        else:
            argv.append(f"--lines={INITIAL_LINES}")
        return argv

    def collect(self) -> list[LogEntry]:
        if not self.supported:
            return []
        output = self._runner(self._argv(self._state.get(CURSOR_KEY)))
        entries: list[LogEntry] = []
        last_cursor: str | None = None
        for line in output.splitlines():
            if len(entries) >= self._max:
                break
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            last_cursor = raw.get("__CURSOR") or last_cursor
            entry = parse_entry(raw)
            if entry is not None:
                entries.append(entry)
        if last_cursor:
            self._state.set(CURSOR_KEY, last_cursor)
        return entries
