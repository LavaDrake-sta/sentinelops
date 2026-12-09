"""Process-level concerns: single-instance lock and the persistent state file."""

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, BinaryIO


class AlreadyRunningError(RuntimeError):
    pass


def default_runtime_dir() -> Path:
    # systemd creates /run/sentinelops (RuntimeDirectory=) and /var/lib/sentinelops
    # (StateDirectory=) for the service user; fall back to the temp dir elsewhere.
    run = Path("/run/sentinelops")
    return run if run.is_dir() and os.access(run, os.W_OK) else Path(tempfile.gettempdir())


def default_state_dir() -> Path:
    state = Path("/var/lib/sentinelops")
    if state.is_dir() and os.access(state, os.W_OK):
        return state
    return Path(tempfile.gettempdir()) / "sentinelops-agent"


class InstanceLock:
    """An OS-level exclusive lock on a file. The OS releases it when the process dies,
    even on a crash, so a stale lock file never blocks a restart."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: BinaryIO | None = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if sys.platform == "win32":  # pragma: no cover - Windows only
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined,unused-ignore]
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise AlreadyRunningError(
                f"another sentinel-agent is already running (lock: {self.path})"
            ) from exc
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode())
        handle.flush()
        self._handle = handle

    def release(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None

    def __enter__(self) -> "InstanceLock":
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


class StateStore:
    """Small JSON key/value file (journald cursor, file offsets) that survives restarts.
    Written atomically (temp file + rename), so a crash never leaves it half-written."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: dict[str, Any] = {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._data = loaded
        except (OSError, ValueError):
            pass

    def get(self, key: str) -> Any:
        return self._data.get(key)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data), encoding="utf-8")
        os.replace(tmp, self.path)
