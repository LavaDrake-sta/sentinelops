import logging
from collections.abc import Callable
from pathlib import Path

from sentinel_agent.logs.agent_handler import AgentLogHandler
from sentinel_agent.logs.files import FileTailer
from sentinel_agent.logs.journald import JournaldCollector
from sentinel_agent.runtime import StateStore
from sentinel_agent.schemas import LogEntry

logger = logging.getLogger(__name__)


class LogCollector:
    """Combines all log sources. Each source is isolated: one failing (e.g. a log file
    the agent may not read) does not stop the others."""

    def __init__(
        self,
        *,
        state: StateStore,
        journald: bool,
        files: list[Path],
        agent_handler: AgentLogHandler | None,
        journald_collector: JournaldCollector | None = None,
    ) -> None:
        self._sources: list[tuple[str, Callable[[], list[LogEntry]]]] = []
        if journald:
            collector = journald_collector or JournaldCollector(state)
            if collector.supported:
                self._sources.append(("journald", collector.collect))
        for path in files:
            self._sources.append((f"file:{path}", FileTailer(path, state).collect))
        if agent_handler is not None:
            self._sources.append(("agent", agent_handler.drain))
        self._failing: set[str] = set()

    def collect(self) -> list[LogEntry]:
        entries: list[LogEntry] = []
        for name, source in self._sources:
            try:
                entries.extend(source())
                self._failing.discard(name)
            except Exception as exc:  # noqa: BLE001 - isolate each source
                if name not in self._failing:  # log once per outage, not every 15 s
                    logger.warning(
                        "log_source_failed", extra={"collector": name, "reason": str(exc)}
                    )
                    self._failing.add(name)
        return entries
