"""Sessions, listening ports and watched files: the parts of security that are *state*.

The agent reports the state with every snapshot; the server compares it with the
previous one and records what changed (a new port, a changed authorized_keys). Keeping
the diff on the server means a restarted agent cannot "forget" a baseline.
"""

from __future__ import annotations

import glob
import hashlib
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import psutil

from sentinel_agent.schemas import ListeningSocket, LoginSession, SecurityState, WatchedFile

# Files whose change usually means someone changed who can log in or become root.
DEFAULT_WATCHED_FILES = (
    [
        "/etc/passwd",
        "/etc/shadow",
        "/etc/group",
        "/etc/sudoers",
        "/etc/sudoers.d/*",
        "/etc/ssh/sshd_config",
        "/root/.ssh/authorized_keys",
        "/home/*/.ssh/authorized_keys",
    ]
    if sys.platform.startswith("linux")
    else []
)
MAX_HASHED_BYTES = 4 * 1024 * 1024
MAX_FILES = 200


def _hash(path: Path) -> WatchedFile:
    try:
        stat = path.stat()
        if stat.st_size > MAX_HASHED_BYTES:
            return WatchedFile(path=str(path), status="unreadable", size_bytes=stat.st_size)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return WatchedFile(path=str(path), status="missing")
    except OSError:
        # e.g. /etc/shadow without CAP_DAC_READ_SEARCH: report it, never guess.
        return WatchedFile(path=str(path), status="unreadable")
    return WatchedFile(
        path=str(path),
        status="ok",
        sha256=digest,
        size_bytes=stat.st_size,
        modified_at=datetime.fromtimestamp(stat.st_mtime, UTC),
    )


def watched_files(patterns: list[str]) -> list[WatchedFile]:
    """Plain paths are always reported (so a deleted file shows as missing); glob
    patterns report what currently matches (a new user's authorized_keys appears)."""
    out: dict[str, WatchedFile] = {}
    for pattern in patterns:
        matches = sorted(glob.glob(pattern)) if glob.has_magic(pattern) else [pattern]
        for match in matches:
            if len(out) >= MAX_FILES:
                break
            out.setdefault(match, _hash(Path(match)))
    return sorted(out.values(), key=lambda f: f.path)


class SecurityStateCollector:
    name = "security"

    def __init__(self, watched: list[str], ps: ModuleType = psutil) -> None:
        self._ps = ps
        self._watched = watched

    def _sessions(self) -> list[LoginSession]:
        return [
            LoginSession(
                user=u.name,
                terminal=u.terminal or None,
                host=u.host or None,
                started_at=datetime.fromtimestamp(u.started, UTC),
            )
            for u in self._ps.users()
        ]

    def _listening(self) -> list[ListeningSocket]:
        sockets: dict[tuple[str, str, int], ListeningSocket] = {}
        for conn in self._ps.net_connections(kind="tcp"):
            if conn.status != self._ps.CONN_LISTEN or not conn.laddr:
                continue
            protocol = "tcp6" if conn.family == socket.AF_INET6 else "tcp"
            name: str | None = None
            if conn.pid:
                try:
                    name = self._ps.Process(conn.pid).name()
                except (self._ps.NoSuchProcess, self._ps.AccessDenied):
                    name = None
            key = (protocol, conn.laddr.ip, conn.laddr.port)
            sockets[key] = ListeningSocket(
                protocol=protocol,
                address=conn.laddr.ip,
                port=conn.laddr.port,
                pid=conn.pid,
                process=name,
            )
        return sorted(sockets.values(), key=lambda s: (s.port, s.protocol, s.address))

    def collect(self) -> SecurityState:
        return SecurityState(
            sessions=self._sessions(),
            listening=self._listening(),
            files=watched_files(self._watched),
        )
