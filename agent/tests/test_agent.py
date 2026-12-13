"""Agent loop behaviour with a scripted sender and a manual clock."""

import threading
import time
from collections.abc import Iterator

import pytest

from sentinel_agent.agent import AUTH_RETRY_FLOOR_SECONDS, Agent
from sentinel_agent.backoff import Backoff
from sentinel_agent.buffer import BoundedBuffer, SnapshotBuffer
from sentinel_agent.schemas import (
    LogBatch,
    LogEntry,
    MetricsBatch,
    RecoveryCommand,
    RecoveryResult,
    SecurityEventBatch,
    Snapshot,
)
from sentinel_agent.transport import AuthError, EndpointError, RejectedError, TransientError
from tests.fakes import FakeClock, make_agent_info, make_snapshot


class ScriptedSender:
    """Raises the next scripted error, or accepts when the script says None."""

    def __init__(self, script: list[Exception | None] | None = None) -> None:
        self.script = list(script or [])
        self.sent: list[MetricsBatch] = []
        self.sent_logs: list[LogBatch] = []
        self.security: list[SecurityEventBatch] = []

    def send(self, batch: MetricsBatch) -> None:
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        self.sent.append(batch)

    def send_logs(self, batch: LogBatch) -> None:
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        self.sent_logs.append(batch)

    def send_security_events(self, batch: SecurityEventBatch) -> None:
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        self.security.append(batch)

    def claim_recovery(self) -> list[RecoveryCommand]:
        return []

    def report_recovery(self, action_id: str, result: RecoveryResult) -> None:
        pass


def snapshots() -> Iterator[Snapshot]:
    minute = 0
    while True:
        yield make_snapshot(minute % 60)
        minute += 1


def make_agent(
    sender: ScriptedSender, clock: FakeClock, *, buffer_size: int = 100, chunk: int = 20
) -> Agent:
    source = snapshots()
    return Agent(
        collect=lambda: next(source),
        sender=sender,
        agent_info=make_agent_info(),
        buffer=SnapshotBuffer(buffer_size),
        backoff=Backoff(base=2, cap=300, rng=lambda: 0.0),
        interval_seconds=15,
        max_snapshots_per_request=chunk,
        clock=clock,
    )


def test_tick_collects_and_sends() -> None:
    sender, clock = ScriptedSender(), FakeClock()
    agent = make_agent(sender, clock)

    agent.tick()

    assert len(sender.sent) == 1
    assert len(agent.buffer) == 0


def test_outage_keeps_data_and_backs_off_then_delivers_everything() -> None:
    sender = ScriptedSender([TransientError("down"), TransientError("down")])
    clock = FakeClock()
    agent = make_agent(sender, clock)

    agent.tick()  # fails -> retry in 1 s (base 2, jitter 0 -> 1)
    assert len(agent.buffer) == 1
    assert agent.retry_at == clock.now + 1

    clock.advance(15)
    agent.tick()  # retry allowed, fails again -> retry in 2 s
    assert len(agent.buffer) == 2
    assert agent.retry_at == clock.now + 2

    clock.advance(1)
    agent.flush()  # still inside the backoff window: no request
    assert sender.sent == []

    clock.advance(14)
    agent.tick()  # API is back: all three snapshots go out, oldest first

    assert len(agent.buffer) == 0
    sent = [s.uptime_seconds for batch in sender.sent for s in batch.snapshots]
    assert sent == [100, 101, 102]
    assert agent.retry_at == 0.0


def test_large_backlog_is_sent_in_chunks() -> None:
    sender = ScriptedSender([TransientError("down")])
    clock = FakeClock()
    agent = make_agent(sender, clock, chunk=2)

    agent.tick()
    for _ in range(4):
        clock.advance(15)
        agent.buffer.append(make_snapshot())
    agent.flush()

    assert [len(batch.snapshots) for batch in sender.sent] == [2, 2, 1]


def test_retry_after_from_server_is_respected() -> None:
    sender = ScriptedSender([TransientError("busy", status=429, retry_after=120)])
    clock = FakeClock()
    agent = make_agent(sender, clock)

    agent.tick()

    assert agent.retry_at == clock.now + 120


@pytest.mark.parametrize(
    "error", [AuthError("HTTP 401", status=401), EndpointError("HTTP 404", status=404)]
)
def test_config_errors_keep_data_and_wait_at_least_a_minute(error: Exception) -> None:
    sender = ScriptedSender([error])
    clock = FakeClock()
    agent = make_agent(sender, clock)

    agent.tick()

    assert len(agent.buffer) == 1
    assert agent.retry_at == clock.now + AUTH_RETRY_FLOOR_SECONDS


def test_rejected_batch_is_dropped_and_sending_continues() -> None:
    sender = ScriptedSender([RejectedError("HTTP 422", status=422)])
    clock = FakeClock()
    agent = make_agent(sender, clock, chunk=1)
    agent.buffer.append(make_snapshot(30))

    agent.tick()  # first chunk rejected and dropped, second chunk delivered

    assert len(agent.buffer) == 0
    assert [b.snapshots[0].uptime_seconds for b in sender.sent] == [100]


def test_long_outage_is_bounded_by_buffer_size() -> None:
    sender = ScriptedSender([TransientError("down")] * 100)
    clock = FakeClock()
    agent = make_agent(sender, clock, buffer_size=5)

    for _ in range(12):
        agent.tick()
        clock.advance(400)  # past any backoff

    assert len(agent.buffer) == 5
    assert agent.buffer.dropped == 7


def test_run_stops_promptly_when_stop_event_is_set() -> None:
    sender = ScriptedSender()
    agent = make_agent(sender, FakeClock())
    agent._clock = time.monotonic  # real clock for the real loop
    agent._interval = 3600  # would sleep for an hour if stop did not interrupt the wait

    thread = threading.Thread(target=agent.run)
    thread.start()
    agent.stop()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert len(sender.sent) == 1


def log(n: int) -> LogEntry:
    from datetime import UTC, datetime

    return LogEntry(
        source="journald",
        source_name="nginx.service",
        level="error",
        message=f"line {n}",
        logged_at=datetime.now(UTC),
        dedup_key=f"k{n:08d}",
    )


def make_agent_with_logs(
    sender: ScriptedSender, clock: FakeClock, logs: list[list[LogEntry]]
) -> Agent:
    agent = make_agent(sender, clock)
    batches = iter(logs)
    agent._collect_logs = lambda: next(batches, [])
    agent.log_buffer = BoundedBuffer(100)
    return agent


def test_logs_are_shipped_after_metrics() -> None:
    sender, clock = ScriptedSender(), FakeClock()
    agent = make_agent_with_logs(sender, clock, [[log(1), log(2)]])

    agent.tick()

    assert len(sender.sent) == 1
    assert [e.message for b in sender.sent_logs for e in b.entries] == ["line 1", "line 2"]
    assert agent.log_buffer is not None and len(agent.log_buffer) == 0


def test_logs_wait_while_the_api_is_down_then_arrive() -> None:
    sender = ScriptedSender([TransientError("down")])
    clock = FakeClock()
    agent = make_agent_with_logs(sender, clock, [[log(1)], [log(2)]])

    agent.tick()  # metrics fail: logs are not even attempted, both stay buffered
    assert sender.sent_logs == []
    assert agent.log_buffer is not None and len(agent.log_buffer) == 1

    clock.advance(15)
    agent.tick()

    assert [e.message for b in sender.sent_logs for e in b.entries] == ["line 1", "line 2"]


def test_duplicate_machine_conflict_backs_off_like_auth_errors() -> None:
    sender = ScriptedSender([AuthError("HTTP 409 agent_duplicated", status=409)])
    clock = FakeClock()
    agent = make_agent(sender, clock)

    agent.tick()

    assert agent.retry_at >= clock.now + AUTH_RETRY_FLOOR_SECONDS


def test_security_events_are_shipped_after_logs() -> None:
    from datetime import UTC, datetime

    from sentinel_agent.schemas import SecurityEvent

    sender, clock = ScriptedSender(), FakeClock()
    event = SecurityEvent(
        kind="login_failed",
        occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
        user="root",
        source_ip="203.0.113.7",
        message="Failed password for root",
        dedup_key="k" * 16,
    )
    shots = snapshots()
    agent = Agent(
        collect=lambda: next(shots),
        sender=sender,
        agent_info=make_agent_info(),
        buffer=SnapshotBuffer(10),
        backoff=Backoff(2, 60),
        interval_seconds=15,
        max_snapshots_per_request=20,
        collect_security_events=lambda: [event],
        security_buffer=BoundedBuffer(10),
        clock=clock,
    )

    agent.tick()

    assert [e.source_ip for b in sender.security for e in b.events] == ["203.0.113.7"]
    assert agent.security_buffer is not None and len(agent.security_buffer) == 0


def test_every_batch_says_how_much_is_waiting_and_how_much_was_lost() -> None:
    # Room for two snapshots; three cycles fail, the fourth collects one more and sends.
    sender = ScriptedSender([TransientError("down")] * 3)
    clock = FakeClock()
    agent = make_agent(sender, clock, buffer_size=2)
    for _ in range(3):
        agent.tick()
        clock.advance(400)

    agent.tick()  # the API is back: four collected, room for two, so two were lost

    delivery = sender.sent[0].agent.delivery
    assert delivery is not None
    assert delivery.dropped_snapshots == 2
    assert delivery.buffered_snapshots == 2  # what was waiting when this batch went out


def test_the_agent_reports_what_it_watches() -> None:
    from sentinel_agent.config import load_config
    from sentinel_agent.snapshot import build_scope

    config = load_config(
        None,
        env={
            "SENTINEL_AGENT_API_URL": "https://api.example.com",
            "SENTINEL_AGENT_TOKEN": "t",
            "SENTINEL_AGENT_SERVICES": "nginx,cron",
            "SENTINEL_AGENT_PROCESSES": "nginx",
        },
    )
    scope = build_scope(config)
    assert scope.services == ["nginx.service", "cron.service"]
    assert scope.processes == ["nginx"]
    assert scope.interval_seconds == config.interval_seconds
    assert scope.security
    # The defaults depend on the platform (none on Windows): what is reported is the config.
    assert scope.watched_files == config.security.watched_files
