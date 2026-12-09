"""Ships the agent's own warnings and errors, so problems with the agent itself (bad
token, unreachable API, a failing collector) are visible in the dashboard."""

import logging
import uuid
from collections import deque
from datetime import UTC, datetime

from sentinel_agent.schemas import LogEntry, LogLevel

_LEVELS: dict[int, LogLevel] = {
    logging.WARNING: "warning",
    logging.ERROR: "error",
    logging.CRITICAL: "critical",
}


class AgentLogHandler(logging.Handler):
    def __init__(self, capacity: int = 500) -> None:
        super().__init__(level=logging.WARNING)
        self._records: deque[LogEntry] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            extra = {
                k: v
                for k, v in record.__dict__.items()
                if k in ("error", "status", "collector", "reason", "retry_in_s", "buffered")
            }
            if extra:
                message = f"{message} {extra}"
            self._records.append(
                LogEntry(
                    source="agent",
                    source_name=record.name,
                    level=_LEVELS.get(
                        record.levelno, "critical" if record.levelno > 40 else "warning"
                    ),
                    message=message,
                    logged_at=datetime.fromtimestamp(record.created, UTC),
                    dedup_key=uuid.uuid4().hex,
                )
            )
        except Exception:  # noqa: BLE001 - a log handler must never raise
            self.handleError(record)

    def drain(self) -> list[LogEntry]:
        items = list(self._records)
        self._records.clear()
        return items
