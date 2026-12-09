"""systemd unit status via `systemctl show`.

Security: the argv is fixed and built as a list (never a shell string); unit names were
validated against a strict pattern when the config was loaded, and `--` ends option
parsing so a name can never be read as a flag. Reading unit state needs no privileges.
"""

import logging
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from sentinel_agent.schemas import ServiceStatus

logger = logging.getLogger(__name__)

Runner = Callable[[Sequence[str]], str]
PROPERTIES = "Id,LoadState,ActiveState,SubState"


def systemd_is_running() -> bool:
    """Same test as sd_booted(3): systemctl can be installed (e.g. in a container)
    without systemd actually being PID 1."""
    return Path("/run/systemd/system").is_dir()


def run_command(argv: Sequence[str]) -> str:
    result = subprocess.run(  # noqa: S603 - fixed argv, validated unit names, no shell
        list(argv), capture_output=True, text=True, timeout=5, check=False
    )
    if result.returncode != 0 and not result.stdout:
        raise RuntimeError(f"systemctl exited with {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def parse_systemctl_show(output: str, units: Sequence[str]) -> list[ServiceStatus]:
    by_id: dict[str, dict[str, str]] = {}
    for block in output.strip().split("\n\n"):
        props = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" in props:
            by_id[props["Id"]] = props

    statuses = []
    for unit in units:
        props = by_id.get(unit, {})
        statuses.append(
            ServiceStatus(
                name=unit,
                load_state=props.get("LoadState", "unknown"),
                active_state=props.get("ActiveState", "unknown"),
                sub_state=props.get("SubState", "unknown"),
            )
        )
    return statuses


class ServiceCollector:
    name = "services"

    def __init__(
        self,
        units: Sequence[str],
        runner: Runner = run_command,
        systemctl_path: str | None = None,
        systemd_running: Callable[[], bool] = systemd_is_running,
    ) -> None:
        self._units = list(units)
        self._runner = runner
        self._systemctl = systemctl_path or shutil.which("systemctl")
        self._supported = self._systemctl is not None and systemd_running()
        if self._units and not self._supported:
            logger.warning(
                "systemd_unavailable_services_not_monitored", extra={"units": self._units}
            )

    @property
    def supported(self) -> bool:
        return self._supported

    def collect(self) -> list[ServiceStatus]:
        if not self._units or not self._supported or self._systemctl is None:
            return []
        output = self._runner(
            [self._systemctl, "show", f"--property={PROPERTIES}", "--", *self._units]
        )
        return parse_systemctl_show(output, self._units)
