"""The served installer: its systemd unit must not drift from the agent's own."""

from pathlib import Path

import pytest

from app.api.install import SYSTEMD_UNIT

AGENT_UNIT = Path(__file__).resolve().parents[3] / "agent" / "deploy" / "sentinel-agent.service"
INSTALL_SH = Path(__file__).resolve().parents[2] / "app" / "assets" / "install.sh"


def directives(unit: str) -> list[str]:
    return [
        line.strip()
        for line in unit.splitlines()
        if line.strip()
        and not line.lstrip().startswith("#")
        and not line.startswith("Documentation=")
    ]


@pytest.mark.skipif(not AGENT_UNIT.exists(), reason="agent sources are not next to the backend")
def test_served_unit_matches_the_agents_unit() -> None:
    # Regression: the served copy kept an empty CapabilityBoundingSet after Phase 7b gave
    # the agent CAP_DAC_READ_SEARCH, so agents installed this way could not hash shadow.
    assert directives(SYSTEMD_UNIT) == directives(AGENT_UNIT.read_text(encoding="utf-8"))


def test_the_polkit_rule_allows_only_restart_for_the_agent_user() -> None:
    script = INSTALL_SH.read_text(encoding="utf-8")
    assert '--allow-restart) ALLOW_RESTART="$2"' in script
    assert 'action.lookup("verb") === "restart"' in script
    assert 'subject.user === "${SERVICE_USER}"' in script
    # Without the flag the permission is removed again.
    assert 'rm -f "$POLKIT_RULE"' in script
