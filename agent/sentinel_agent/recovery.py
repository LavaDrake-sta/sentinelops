"""Controlled recovery on the host: the last of four checks, and the executor.

What can run is decided here, by this host's configuration, whatever the API asks:
- restart_service: only units listed in `recovery.restart_services`
- health_check:    read-only, on those units and on the watched `collection.services`

How it runs:
- argv lists, never a shell; unit names were validated when the config was loaded, and
  `--` ends option parsing, so a name can never become a flag or a second command.
- The agent stays unprivileged. `systemctl restart` asks systemd over D-Bus, and a
  polkit rule written by the installer allows exactly that verb on exactly these units
  for the agent's user (see deploy/50-sentinelops-agent.rules). Nothing else changes:
  NoNewPrivileges stays on and no capability is added.
- Output is trimmed to what the API stores (8000 characters).
"""

import logging
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sentinel_agent.collectors.services import systemd_is_running
from sentinel_agent.config import RecoveryConfig
from sentinel_agent.schemas import RecoveryCommand, RecoveryOffer, RecoveryResult

logger = logging.getLogger(__name__)

MAX_OUTPUT = 8000
HEALTH_PROPERTIES = "ActiveState,SubState,MainPID,NRestarts,ActiveEnterTimestamp"


@dataclass(frozen=True)
class Completed:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], float], Completed]


def run(argv: Sequence[str], timeout: float) -> Completed:
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, validated unit names, no shell
            list(argv), capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return Completed(124, "", f"timed out after {timeout:g} s")
    return Completed(result.returncode, result.stdout, result.stderr)


def _trim(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_OUTPUT else "…" + text[-(MAX_OUTPUT - 1) :]


class RecoveryExecutor:
    def __init__(
        self,
        config: RecoveryConfig,
        watched_services: Sequence[str] = (),
        *,
        runner: Runner = run,
        systemctl_path: str | None = None,
        systemd_running: Callable[[], bool] = systemd_is_running,
        platform: str = sys.platform,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._config = config
        self._runner = runner
        self._now = now
        self._systemctl = systemctl_path or shutil.which("systemctl")
        self.available = (
            config.enabled
            and platform.startswith("linux")
            and self._systemctl is not None
            and systemd_running()
        )
        if config.enabled and not self.available:
            logger.warning("recovery_unavailable", extra={"reason": "needs Linux with systemd"})
        self._restart = list(config.restart_services)
        self._health = sorted({*config.restart_services, *watched_services})

    def offers(self) -> RecoveryOffer | None:
        if not self.available:
            return None
        return RecoveryOffer(restart_service=self._restart, health_check=self._health)

    def execute(self, command: RecoveryCommand) -> RecoveryResult:
        started = self._now()

        def refuse(reason: str) -> RecoveryResult:
            logger.warning(
                "recovery_refused",
                extra={"action": command.action_type, "target": command.target, "reason": reason},
            )
            return RecoveryResult(
                succeeded=False, output=f"Refused by the agent: {reason}", started_at=started,
                finished_at=self._now(),
            )  # fmt: skip

        if not self.available:
            return refuse("recovery is not available on this host")
        if command.expires_at <= started:
            return refuse("the action expired before it could run")
        if command.action_type == "restart_service" and command.target in self._restart:
            return self._restart_service(command.target, started)
        if command.action_type == "health_check" and command.target in self._health:
            return self._health_check(command.target, started)
        return refuse(f"{command.action_type} on {command.target} is not in the local allowlist")

    def _systemctl_argv(self, *args: str) -> list[str]:
        assert self._systemctl is not None  # noqa: S101 - checked by `available`
        return [self._systemctl, *args]

    def _restart_service(self, unit: str, started: datetime) -> RecoveryResult:
        logger.info("recovery_restart", extra={"unit": unit})
        restart = self._runner(
            self._systemctl_argv("--no-ask-password", "restart", "--", unit),
            self._config.timeout_seconds,
        )
        # Restarted is not the same as running: check what systemd says now.
        state = self._runner(self._systemctl_argv("is-active", "--", unit), 10)
        now_state = state.stdout.strip() or "unknown"
        succeeded = restart.returncode == 0 and now_state == "active"
        lines = [f"$ systemctl restart {unit}", f"exit code {restart.returncode}"]
        if restart.stdout.strip() or restart.stderr.strip():
            lines.append((restart.stdout + restart.stderr).strip())
        lines.append(f"{unit} is now {now_state}")
        logger.info(
            "recovery_restart_done",
            extra={"unit": unit, "exit_code": restart.returncode, "state": now_state},
        )
        return RecoveryResult(
            succeeded=succeeded,
            exit_code=restart.returncode,
            output=_trim("\n".join(lines)),
            started_at=started,
            finished_at=self._now(),
        )

    def _health_check(self, unit: str, started: datetime) -> RecoveryResult:
        shown = self._runner(
            self._systemctl_argv("show", f"--property={HEALTH_PROPERTIES}", "--", unit), 10
        )
        props = dict(line.split("=", 1) for line in shown.stdout.splitlines() if "=" in line)
        return RecoveryResult(
            succeeded=shown.returncode == 0 and props.get("ActiveState") == "active",
            exit_code=shown.returncode,
            output=_trim(shown.stdout or shown.stderr),
            started_at=started,
            finished_at=self._now(),
        )
