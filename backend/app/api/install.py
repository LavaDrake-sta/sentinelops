"""Serves the one-line agent installer.

The script is assembled at startup from app/assets/install.sh and the agent's systemd
unit, with this API's public URL and the agent source filled in.
"""

from functools import lru_cache
from importlib import resources
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse

from app.api.deps import get_app_settings
from app.core.config import Settings

router = APIRouter(tags=["install"])

# The same directives as agent/deploy/sentinel-agent.service, without its comments
# (tests/unit/test_install_script.py keeps the two in step).
SYSTEMD_UNIT = """\
[Unit]
Description=SentinelOps monitoring agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=sentinel-agent
Group=sentinel-agent
SupplementaryGroups=systemd-journal adm
ExecStart=/opt/sentinelops-agent/venv/bin/sentinel-agent --config /etc/sentinelops/agent.yaml
Restart=on-failure
RestartSec=10
TimeoutStopSec=15
RuntimeDirectory=sentinelops
StateDirectory=sentinelops
MemoryMax=100M
CPUQuota=10%
Nice=10
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictRealtime=yes
LockPersonality=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
AmbientCapabilities=CAP_DAC_READ_SEARCH
CapabilityBoundingSet=CAP_DAC_READ_SEARCH

[Install]
WantedBy=multi-user.target"""


@lru_cache
def _template() -> str:
    return (resources.files("app") / "assets" / "install.sh").read_text(encoding="utf-8")


def render_install_script(api_url: str, agent_source: str) -> str:
    return (
        _template()
        .replace("__DEFAULT_API_URL__", api_url)
        .replace("__AGENT_SOURCE__", agent_source)
        .replace("__SYSTEMD_UNIT__", SYSTEMD_UNIT)
    )


@router.get("/install.sh", response_class=PlainTextResponse)
async def install_script(
    request: Request, settings: Annotated[Settings, Depends(get_app_settings)]
) -> PlainTextResponse:
    api_url = (settings.public_api_url or str(request.base_url)).rstrip("/")
    return PlainTextResponse(
        render_install_script(api_url, settings.agent_install_source),
        media_type="text/x-shellscript",
    )
