"""Optional outbound notification: POST alert changes to a webhook.

The payload is plain JSON with a `text` field, which Slack and Discord-compatible
incoming webhooks render as a message. Delivery is best effort: a failing webhook is
logged and never blocks the engine.
"""

import asyncio
import json
import logging
import urllib.request

from app.alerts.engine import EngineReport

logger = logging.getLogger(__name__)


def _message(report: EngineReport) -> str:
    lines = [f"[{a.severity.upper()}] {a.title}" for a in report.opened]
    lines += [f"[RESOLVED] {a.title}" for a in report.resolved]
    return "\n".join(lines)


def _post(url: str, payload: bytes) -> None:
    request = urllib.request.Request(  # noqa: S310 - admin-configured URL
        url, data=payload, method="POST", headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - admin-configured URL
        response.read()


async def send_webhook(url: str, report: EngineReport) -> None:
    if not (report.opened or report.resolved):
        return
    payload = json.dumps(
        {
            "text": _message(report),
            "opened": [
                {"id": str(a.id), "title": a.title, "severity": a.severity} for a in report.opened
            ],
            "resolved": [{"id": str(a.id), "title": a.title} for a in report.resolved],
        }
    ).encode()
    try:
        await asyncio.to_thread(_post, url, payload)
    except Exception as exc:  # noqa: BLE001 - best effort by design
        logger.warning("alert_webhook_failed", extra={"error": str(exc)})
