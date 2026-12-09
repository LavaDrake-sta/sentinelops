import json
import logging
import os
from collections.abc import Sequence
from pathlib import Path

import pytest

from sentinel_agent.logs.agent_handler import AgentLogHandler
from sentinel_agent.logs.collector import LogCollector
from sentinel_agent.logs.files import FileTailer, detect_level
from sentinel_agent.logs.journald import CURSOR_KEY, JournaldCollector, parse_entry
from sentinel_agent.runtime import StateStore


@pytest.fixture
def state(tmp_path: Path) -> StateStore:
    return StateStore(tmp_path / "state.json")


# ---------------------------------------------------------------- journald


def journal_line(cursor: str, priority: int, message: object, **extra: str) -> str:
    entry = {
        "__CURSOR": cursor,
        "__REALTIME_TIMESTAMP": "1765280000000000",
        "PRIORITY": str(priority),
        "MESSAGE": message,
        "_SYSTEMD_UNIT": "nginx.service",
        **extra,
    }
    return json.dumps(entry)


def test_parse_entry_maps_priority_to_level() -> None:
    crit = parse_entry(json.loads(journal_line("c1", 2, "out of memory")))
    err = parse_entry(json.loads(journal_line("c2", 3, "connect() failed")))
    warn = parse_entry(json.loads(journal_line("c3", 4, "slow request")))
    info = parse_entry(json.loads(journal_line("c4", 6, "started")))

    assert (crit and crit.level, err and err.level, warn and warn.level) == (
        "critical",
        "error",
        "warning",
    )
    assert info is None
    assert crit is not None and crit.source_name == "nginx.service"
    assert crit.dedup_key != (err and err.dedup_key)


def test_parse_entry_decodes_byte_array_messages_and_kernel() -> None:
    raw = json.loads(journal_line("c1", 3, list("שגיאה".encode()), _TRANSPORT="kernel"))

    entry = parse_entry(raw)

    assert entry is not None
    assert entry.message == "שגיאה"
    assert entry.source_name == "kernel"


def test_agent_own_journal_lines_are_skipped() -> None:
    raw = json.loads(journal_line("c1", 3, "x", _SYSTEMD_UNIT="sentinel-agent.service"))

    assert parse_entry(raw) is None


def test_journald_resumes_from_saved_cursor(state: StateStore) -> None:
    calls: list[Sequence[str]] = []
    outputs = iter(
        [
            "\n".join([journal_line("c1", 3, "first"), journal_line("c2", 6, "info only")]),
            journal_line("c3", 4, "second"),
        ]
    )

    def runner(argv: Sequence[str]) -> str:
        calls.append(argv)
        return next(outputs)

    collector = JournaldCollector(
        state, runner=runner, journalctl_path="/usr/bin/journalctl", systemd_running=lambda: True
    )

    first = collector.collect()
    second = collector.collect()

    assert [e.message for e in first] == ["first"]
    assert [e.message for e in second] == ["second"]
    assert "--lines=100" in calls[0]  # first run: only recent history
    assert "--after-cursor=c2" in calls[1]  # resumes after the last line *seen*
    assert state.get(CURSOR_KEY) == "c3"
    assert StateStore(state.path).get(CURSOR_KEY) == "c3"  # persisted to disk


def test_journald_is_a_no_op_without_systemd(state: StateStore) -> None:
    collector = JournaldCollector(state, journalctl_path=None, systemd_running=lambda: False)

    assert collector.supported is False
    assert collector.collect() == []


# ---------------------------------------------------------------- files


@pytest.mark.parametrize(
    ("line", "level"),
    [
        ("2026/12/09 10:00:01 [error] 123#0: connect() failed", "error"),
        ("2026/12/09 10:00:01 [crit] 123#0: SSL_do_handshake() failed", "critical"),
        ("2026/12/09 10:00:01 [warn] 123#0: an upstream response is buffered", "warning"),
        ("ERROR:root:payment failed", "error"),
        ("Traceback (most recent call last):", "error"),
        ("FATAL: password authentication failed", "critical"),
        ("GET /health 200 3ms", None),
        ("terrorist-free zone", None),  # word boundaries: no false "error"
    ],
)
def test_detect_level(line: str, level: str | None) -> None:
    assert detect_level(line) == level


def append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)


def test_tailer_starts_at_end_then_ships_new_warning_lines(
    tmp_path: Path, state: StateStore
) -> None:
    log = tmp_path / "app.log"
    log.write_text("ERROR old history, must not be shipped\n", encoding="utf-8")
    tailer = FileTailer(log, state)

    assert tailer.collect() == []

    append(log, "INFO request ok\nERROR db connection lost\nWARNING slow query 2.3s\n")
    entries = tailer.collect()

    assert [(e.level, e.message) for e in entries] == [
        ("error", "ERROR db connection lost"),
        ("warning", "WARNING slow query 2.3s"),
    ]
    assert all(e.source == "file" and e.source_name == str(log) for e in entries)
    assert len({e.dedup_key for e in entries}) == 2
    assert tailer.collect() == []  # nothing new


def test_tailer_waits_for_a_complete_line(tmp_path: Path, state: StateStore) -> None:
    log = tmp_path / "app.log"
    log.write_text("", encoding="utf-8")
    tailer = FileTailer(log, state)
    tailer.collect()

    append(log, "ERROR half a li")
    assert tailer.collect() == []
    append(log, "ne\n")

    [entry] = tailer.collect()
    assert entry.message == "ERROR half a line"


def test_tailer_follows_rotation(tmp_path: Path, state: StateStore) -> None:
    log = tmp_path / "app.log"
    log.write_text("x\n" * 50, encoding="utf-8")
    tailer = FileTailer(log, state)
    tailer.collect()

    os.replace(log, tmp_path / "app.log.1")  # logrotate: rename, then a new file
    log.write_text("ERROR first line of the new file\n", encoding="utf-8")

    assert [e.message for e in tailer.collect()] == ["ERROR first line of the new file"]


def test_tailer_handles_truncation(tmp_path: Path, state: StateStore) -> None:
    log = tmp_path / "app.log"
    log.write_text("x\n" * 50, encoding="utf-8")
    tailer = FileTailer(log, state)
    tailer.collect()

    log.write_text("ERROR after copytruncate\n", encoding="utf-8")  # same inode, smaller

    assert [e.message for e in tailer.collect()] == ["ERROR after copytruncate"]


def test_tailer_ignores_missing_file(tmp_path: Path, state: StateStore) -> None:
    assert FileTailer(tmp_path / "nope.log", state).collect() == []


# ---------------------------------------------------------------- agent's own logs


def test_agent_handler_captures_warnings_only() -> None:
    handler = AgentLogHandler()
    log = logging.getLogger("sentinel_agent.test_handler")
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    try:
        log.info("routine")
        log.warning("send_failed_will_retry", extra={"status": 503})
        log.error("batch_rejected")
    finally:
        log.removeHandler(handler)

    entries = handler.drain()

    assert [(e.level, e.source) for e in entries] == [("warning", "agent"), ("error", "agent")]
    assert "'status': 503" in entries[0].message
    assert handler.drain() == []


# ---------------------------------------------------------------- combined


def test_one_broken_source_does_not_stop_the_others(tmp_path: Path, state: StateStore) -> None:
    good = tmp_path / "good.log"
    good.write_text("", encoding="utf-8")
    unreadable = tmp_path / "dir.log"
    unreadable.mkdir()  # a directory: opening it as a file fails
    unreadable_state = {"inode": os.stat(unreadable).st_ino, "offset": 0}
    state.set(f"file:{unreadable}", unreadable_state)
    collector = LogCollector(
        state=state, journald=False, files=[unreadable, good], agent_handler=None
    )
    collector.collect()

    append(good, "ERROR still shipped\n")

    assert [e.message for e in collector.collect()] == ["ERROR still shipped"]
