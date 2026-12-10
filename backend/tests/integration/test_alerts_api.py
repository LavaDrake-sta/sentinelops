"""Alerts and rules over HTTP: list, acknowledge, resolve, rule CRUD and validation."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.engine import evaluate_all
from tests.integration.test_alert_engine import Fleet

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
DISK_RULE = {
    "name": "Disk above 90%",
    "metric": "disk_percent",
    "comparison": "gt",
    "threshold": 90,
    "severity": "critical",
    "cooldown_seconds": 0,
}


async def firing_disk_alert(api: AsyncClient, db_session: AsyncSession) -> dict:  # type: ignore[type-arg]
    fleet = Fleet(api)
    await fleet.add("web-1")
    rule = (await api.post("/api/v1/alert-rules", json=DISK_RULE)).json()
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1, disk=97)
    await evaluate_all(db_session, now=NOW)
    return rule


async def test_active_alert_lifecycle_over_http(api: AsyncClient, db_session: AsyncSession) -> None:
    rule = await firing_disk_alert(api, db_session)

    page = (await api.get("/api/v1/alerts")).json()
    assert page["total"] == 1
    alert = page["items"][0]
    assert alert["server_name"] == "web-1" and alert["status"] == "open"
    assert alert["title"] == "web-1 /: Disk 97% (> 90%)"

    acked = (await api.post(f"/api/v1/alerts/{alert['id']}/acknowledge")).json()
    assert acked["status"] == "acknowledged" and acked["acknowledged_at"]

    rules = (await api.get("/api/v1/alert-rules")).json()
    assert [r["active_alerts"] for r in rules if r["id"] == rule["id"]] == [1]

    resolved = (await api.post(f"/api/v1/alerts/{alert['id']}/resolve")).json()
    assert resolved["status"] == "resolved"
    assert (await api.get("/api/v1/alerts")).json()["total"] == 0
    history = (await api.get("/api/v1/alerts", params={"state": "resolved"})).json()
    assert history["items"][0]["id"] == alert["id"]

    again = await api.post(f"/api/v1/alerts/{alert['id']}/acknowledge")
    assert again.status_code == 409


async def test_deleting_a_rule_keeps_history_and_resolves_its_alerts(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    rule = await firing_disk_alert(api, db_session)

    assert (await api.delete(f"/api/v1/alert-rules/{rule['id']}")).status_code == 204

    assert (await api.get("/api/v1/alerts")).json()["total"] == 0
    history = (await api.get("/api/v1/alerts", params={"state": "all"})).json()["items"]
    assert history[0]["rule_id"] is None and history[0]["status"] == "resolved"


async def test_changing_a_rule_condition_resolves_alerts_from_the_old_condition(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    rule = await firing_disk_alert(api, db_session)

    renamed = await api.patch(f"/api/v1/alert-rules/{rule['id']}", json={"name": "Disk full"})
    assert renamed.status_code == 200
    assert (await api.get("/api/v1/alerts")).json()["total"] == 1  # rename changes nothing

    await api.patch(f"/api/v1/alert-rules/{rule['id']}", json={"threshold": 99})
    assert (await api.get("/api/v1/alerts")).json()["total"] == 0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"metric": "cpu_percent", "severity": "warning"}, "need a comparison and a threshold"),
        (
            {
                "metric": "disk_percent",
                "detection": "anomaly",
                "sensitivity": 3,
                "severity": "warning",
            },
            "cpu_percent and memory_percent",
        ),
        ({"metric": "cpu_percent", "detection": "anomaly", "severity": "warning"}, "sensitivity"),
    ],
)
async def test_incomplete_rules_are_refused_with_a_clear_message(
    api: AsyncClient,
    body: dict,
    message: str,  # type: ignore[type-arg]
) -> None:
    response = await api.post("/api/v1/alert-rules", json={"name": "x", **body})

    assert response.status_code == 422
    assert message in str(response.json()["error"]["details"])


async def test_service_rule_needs_no_threshold_and_patch_is_revalidated(api: AsyncClient) -> None:
    created = await api.post(
        "/api/v1/alert-rules",
        json={"name": "nginx down", "metric": "service_down", "severity": "critical"},
    )
    assert created.status_code == 201

    cpu = (
        await api.post(
            "/api/v1/alert-rules",
            json={
                "name": "cpu",
                "metric": "cpu_percent",
                "comparison": "gt",
                "threshold": 90,
                "severity": "warning",
            },
        )
    ).json()
    broken = await api.patch(f"/api/v1/alert-rules/{cpu['id']}", json={"threshold": None})
    assert broken.status_code == 422
