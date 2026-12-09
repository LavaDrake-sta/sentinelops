"""Tail application log files and ship the lines that look like warnings or errors.

Handles the three things real log files do:
- they grow          -> continue from the saved byte offset
- they get rotated   -> logrotate renames the file and creates a new one with a
                        different inode: start the new file from the beginning
- they get truncated -> `copytruncate` or `> file`: size < offset, start from 0

A line is shipped only once it is complete (ends with a newline), so a line still being
written is never cut in half. The first time a file is seen, the agent starts at its
end: it ships what happens from now on, not the file's history.
"""

import hashlib
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path

from sentinel_agent.runtime import StateStore
from sentinel_agent.schemas import LogEntry, LogLevel

logger = logging.getLogger(__name__)

LEVEL_PATTERNS: list[tuple[re.Pattern[str], LogLevel]] = [
    (
        re.compile(r"\b(CRITICAL|CRIT|FATAL|EMERG|EMERGENCY|ALERT|PANIC)\b", re.IGNORECASE),
        "critical",
    ),
    (re.compile(r"\b(ERROR|ERR|SEVERE|EXCEPTION|Traceback)\b", re.IGNORECASE), "error"),
    (re.compile(r"\b(WARNING|WARN)\b", re.IGNORECASE), "warning"),
]
MAX_LINE_BYTES = 8192


def detect_level(line: str) -> LogLevel | None:
    for pattern, level in LEVEL_PATTERNS:
        if pattern.search(line):
            return level
    return None


class FileTailer:
    name = "files"

    def __init__(self, path: Path, state: StateStore, *, max_lines: int = 500) -> None:
        self.path = path
        self._state = state
        self._key = f"file:{path}"
        self._max_lines = max_lines

    def collect(self) -> list[LogEntry]:
        try:
            stat = os.stat(self.path)
        except FileNotFoundError:
            return []  # not created yet, or mid-rotation: try again next cycle
        saved = self._state.get(self._key)
        if saved is None:
            self._state.set(self._key, {"inode": stat.st_ino, "offset": stat.st_size})
            return []

        offset = int(saved["offset"])
        if saved["inode"] != stat.st_ino or stat.st_size < offset:
            offset = 0  # rotated or truncated

        entries: list[LogEntry] = []
        with self.path.open("rb") as handle:
            handle.seek(offset)
            for _ in range(self._max_lines):
                start = handle.tell()
                raw = handle.readline(MAX_LINE_BYTES + 1)
                if not raw:
                    break
                if not raw.endswith(b"\n") and len(raw) <= MAX_LINE_BYTES:
                    handle.seek(start)  # incomplete line: wait for the rest
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                level = detect_level(line)
                if level and line.strip():
                    key = f"{self.path}:{stat.st_ino}:{start}"
                    entries.append(
                        LogEntry(
                            source="file",
                            source_name=str(self.path),
                            level=level,
                            message=line,
                            logged_at=datetime.now(UTC),
                            dedup_key=hashlib.sha256(key.encode()).hexdigest()[:40],
                        )
                    )
            offset = handle.tell()

        self._state.set(self._key, {"inode": stat.st_ino, "offset": offset})
        return entries
