"""Controlled recovery on the host: the local allowlist, the executor, the loop."""

import json
import threading
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from sentinel_agent.agent import RECOVERY_PAUSE_SECONDS, Agent
from sentinel_agent.backoff import Backoff
from sentinel_agent.buffer import SnapshotBuffer
from sentinel_agent.config import AgentConfig, RecoveryConfig
from sentinel_agent.recovery import Completed, RecoveryExecutor
from sentinel_agent.schemas import RecoveryCommand, RecoveryResult
from sentinel_agent.transport import HttpSender, RejectedError, TransientError
from tests.fakes import FakeClock, make_agent_info, make_snapshot

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)
SYSTEMCTL = "/usr/bin/systemctl"


class FakeRunner:
    """Records every argv; answers from a script keyed by the systemctl verb."""

    def __init__(self, answers: dict[str, Completed] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.answers = answers or {}

    def __call__(self, argv: Sequence[str], timeout: float) -> Completed:
        self.calls.append(list(argv))
        verb = next(a for a in argv[1:] if not a.startswith("-"))
        return self.answers.get(verb, Completed(0, "", ""))


def executor(
    runner: FakeRunner,
    *,
    enabled: bool = True,
    restart: Sequence[str] = ("nginx",),
    platform: str = "linux",
    systemd: bool = True,
) -> RecoveryExecutor:
    return RecoveryExecutor(
        RecoveryConfig(enabled=enabled, restart_services=list(restart)),
        ["cron.service"],
        runner=runner,
        systemctl_path=SYSTEMCTL,
        systemd_running=lambda: systemd,
        platform=platform,
        now=lambda: NOW,
    )


def command(
    action: str = "restart_service", target: str = "nginx.service", **kw: object
) -> RecoveryCommand:
    fields: dict[str, object] = {
        "id": "a1",
        "action_type": action,
        "target": target,
        "expires_at": NOW + timedelta(minutes=5),
    }
    fields.update(kw)
    return RecoveryCommand.model_validate(fields)


# ------------------------------------------------------------------ what is offered


def test_offers_nothing_unless_turned_on_on_a_linux_host_with_systemd() -> None:
    assert executor(FakeRunner(), enabled=False).offers() is None
    assert executor(FakeRunner(), platform="win32").offers() is None
    assert executor(FakeRunner(), systemd=False).offers() is None

    offers = executor(FakeRunner()).offers()
    assert offers is not None
    assert offers.restart_service == ["nginx.service"]
    # Read-only checks: the restartable units and the watched ones.
    assert offers.health_check == ["cron.service", "nginx.service"]


def test_config_rejects_unit_names_that_could_be_flags_or_commands() -> None:
    for bad in ("-x", "nginx; reboot", "a b", "$(id)", "../etc"):
        with pytest.raises(ValueError, match="invalid systemd unit name"):
            RecoveryConfig(restart_services=[bad])
    assert RecoveryConfig(restart_services=["nginx"]).restart_services == ["nginx.service"]
    assert RecoveryConfig().enabled is False  # off by default


def test_recovery_can_be_turned_on_from_the_environment() -> None:
    from sentinel_agent.config import load_config

    config = load_config(
        None,
        env={
            "SENTINEL_AGENT_API_URL": "https://api.example.com",
            "SENTINEL_AGENT_TOKEN": "t",
            "SENTINEL_AGENT_RECOVERY_ENABLED": "true",
            "SENTINEL_AGENT_RESTART_SERVICES": "nginx, php8.3-fpm",
        },
    )
    assert isinstance(config, AgentConfig)
    assert config.recovery.enabled
    assert config.recovery.restart_services == ["nginx.service", "php8.3-fpm.service"]


# ------------------------------------------------------------------ running


def test_restart_runs_systemctl_without_a_shell_and_checks_the_result() -> None:
    runner = FakeRunner({"is-active": Completed(0, "active\n", "")})
    result = executor(runner).execute(command())

    assert runner.calls == [
        [SYSTEMCTL, "--no-ask-password", "restart", "--", "nginx.service"],
        [SYSTEMCTL, "is-active", "--", "nginx.service"],
    ]
    assert result.succeeded and result.exit_code == 0
    assert "nginx.service is now active" in result.output


def test_a_restart_that_leaves_the_unit_down_is_a_failure() -> None:
    runner = FakeRunner(
        {
            "restart": Completed(
                1, "", "Job for nginx.service failed because the control process exited"
            ),
            "is-active": Completed(3, "failed\n", ""),
        }
    )
    result = executor(runner).execute(command())
    assert not result.succeeded and result.exit_code == 1
    assert "control process exited" in result.output
    assert "nginx.service is now failed" in result.output


def test_restart_exit_zero_but_not_active_is_still_a_failure() -> None:
    runner = FakeRunner({"is-active": Completed(3, "activating\n", "")})
    assert not executor(runner).execute(command()).succeeded


def test_anything_outside_the_local_allowlist_is_refused_without_running() -> None:
    runner = FakeRunner()
    ex = executor(runner)
    for refused in (
        command(target="sshd.service"),  # not listed
        command(action="restart_container", target="nginx.service"),  # unknown kind
        command(action="restart_service", target="cron.service"),  # watched, not restartable
        command(expires_at=NOW - timedelta(seconds=1)),  # expired on the way
    ):
        result = ex.execute(refused)
        assert not result.succeeded
        assert result.output.startswith("Refused by the agent")
    assert runner.calls == []
    assert not executor(runner, enabled=False).execute(command()).succeeded


def test_health_check_is_read_only_and_reports_the_state() -> None:
    runner = FakeRunner(
        {
            "show": Completed(
                0, "ActiveState=active\nSubState=running\nMainPID=812\nNRestarts=0\n", ""
            )
        }
    )
    result = executor(runner).execute(command(action="health_check", target="cron.service"))
    assert result.succeeded
    assert runner.calls[0][:2] == [SYSTEMCTL, "show"]
    assert "restart" not in runner.calls[0]


# ------------------------------------------------------------------ the loop


class RecoverySender:
    def __init__(self) -> None:
        self.to_claim: list[RecoveryCommand] = []
        self.report_errors: list[Exception] = []
        self.reported: list[tuple[str, RecoveryResult]] = []
        self.claims = 0

    def send(self, batch: object) -> None: ...

    def send_logs(self, batch: object) -> None: ...

    def send_security_events(self, batch: object) -> None: ...

    def claim_recovery(self) -> list[RecoveryCommand]:
        self.claims += 1
        claimed, self.to_claim = self.to_claim, []
        return claimed

    def report_recovery(self, action_id: str, result: RecoveryResult) -> None:
        if self.report_errors:
            raise self.report_errors.pop(0)
        self.reported.append((action_id, result))


def loop(sender: RecoverySender, runner: FakeRunner, clock: FakeClock, **kw: object) -> Agent:
    return Agent(
        collect=lambda: make_snapshot(1),
        sender=sender,
        agent_info=make_agent_info(),
        buffer=SnapshotBuffer(10),
        backoff=Backoff(1, 10),
        interval_seconds=15,
        max_snapshots_per_request=10,
        recovery=executor(runner, **kw),  # type: ignore[arg-type]
        clock=clock,
    )


def test_a_lost_result_is_sent_again_but_the_action_never_runs_twice() -> None:
    runner = FakeRunner({"is-active": Completed(0, "active\n", "")})
    sender, clock = RecoverySender(), FakeClock()
    agent = loop(sender, runner, clock)
    sender.to_claim = [command()]
    sender.report_errors = [TransientError("connection reset")]

    agent.tick()
    assert len(runner.calls) == 2  # restart + is-active
    assert sender.reported == [] and len(agent.pending_results) == 1

    agent.tick()  # paused after the failure: nothing happens yet
    assert sender.claims == 1

    clock.advance(RECOVERY_PAUSE_SECONDS)
    agent.tick()
    assert [action_id for action_id, _ in sender.reported] == ["a1"]
    assert agent.pending_results == []
    assert len(runner.calls) == 2  # still ran once


def test_a_rejected_result_is_dropped_not_retried_forever() -> None:
    runner = FakeRunner({"is-active": Completed(0, "active\n", "")})
    sender, clock = RecoverySender(), FakeClock()
    agent = loop(sender, runner, clock)
    sender.to_claim = [command()]
    sender.report_errors = [RejectedError("no such action", status=404)]

    agent.tick()
    assert agent.pending_results == []


def test_without_recovery_the_agent_never_asks_for_work() -> None:
    sender, clock = RecoverySender(), FakeClock()
    agent = loop(sender, FakeRunner(), clock, enabled=False)
    agent.tick()
    assert sender.claims == 0


# ------------------------------------------------------------------ transport


class RecoveryHandler(BaseHTTPRequestHandler):
    status: ClassVar[int] = 200
    paths: ClassVar[list[str]] = []

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        RecoveryHandler.paths.append(self.path)
        if self.path.endswith("/claim"):
            body = json.dumps(
                {
                    "commands": [
                        {
                            "id": "a1",
                            "action_type": "restart_service",
                            "target": "nginx.service",
                            "expires_at": (NOW + timedelta(minutes=5)).isoformat(),
                        }
                    ]
                }
            ).encode()
            self.send_response(200)
        else:
            body = json.dumps({"error": {"code": "not_found", "message": "gone"}}).encode()
            self.send_response(RecoveryHandler.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def api() -> Iterator[str]:
    RecoveryHandler.paths = []
    httpd = HTTPServer(("127.0.0.1", 0), RecoveryHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_claim_and_a_result_the_api_will_never_accept(api: str) -> None:
    sender = HttpSender(api, "tok", timeout=5)
    commands = sender.claim_recovery()
    assert [(c.id, c.target) for c in commands] == [("a1", "nginx.service")]

    result = RecoveryResult(succeeded=True, started_at=NOW, finished_at=NOW)
    for status in (404, 409):
        RecoveryHandler.status = status
        with pytest.raises(RejectedError):
            sender.report_recovery("a1", result)
    assert RecoveryHandler.paths[1] == "/api/agent/v1/recovery/a1/result"
