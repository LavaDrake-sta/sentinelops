"""Incidents: pinned with the server's state when an alert opens, deletable only after review."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.engine import evaluate_all
from app.models import Incident
from app.services.monitoring import purge_old_data
from tests.integration.factories import log_entry
from tests.integration.test_alert_engine import Fleet
from tests.integration.test_ingestion import push_logs

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
CPU_RULE = {
    "name": "CPU above 90% for 5 minutes",
    "metric": "cpu_percent",
    "comparison": "gt",
    "threshold": 90,
    "duration_seconds": 300,
    "severity": "critical",
    "cooldown_seconds": 0,
}


async def cpu_incident(api: AsyncClient, db_session: AsyncSession) -> tuple[Fleet, dict]:  # type: ignore[type-arg]
    fleet = Fleet(api)
    await fleet.add("web-1")
    await api.post("/api/v1/alert-rules", json=CPU_RULE)
    await fleet.report("web-1", NOW - timedelta(minutes=6), 6, cpu=97)
    await push_logs(
        api,
        fleet.tokens["web-1"],
        [
            log_entry("before", message="worker timeout", at=NOW - timedelta(minutes=1)),
            log_entry("long-ago", message="old noise", at=NOW - timedelta(minutes=30)),
        ],
    )
    await evaluate_all(db_session, now=NOW)
    page = (await api.get("/api/v1/incidents")).json()
    assert page["total"] == 1
    return fleet, page["items"][0]


async def test_alert_pins_an_incident_with_the_state_of_that_moment(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    _, summary = await cpu_incident(api, db_session)

    incident = (await api.get(f"/api/v1/incidents/{summary['id']}")).json()
    assert incident["status"] == "pending_review"
    assert incident["title"] == "web-1: CPU 97% (> 90% for 5 min)"
    assert incident["rule_name"] == CPU_RULE["name"] and incident["threshold"] == 90
    ctx = incident["context"]
    assert ctx["cpu"]["percent"] == 97
    assert ctx["top_processes"][0]["name"] == "python3"
    assert ctx["services"][0]["name"] == "nginx.service"
    assert ctx["disks"][0]["mountpoint"] == "/"
    assert [line["message"] for line in incident["logs"]] == ["worker timeout"]  # 30 min ago: out

    alert = (await api.get("/api/v1/alerts")).json()["items"][0]
    assert alert["incident_id"] == summary["id"]
    assert (await api.get("/api/v1/fleet/summary")).json()["pending_incidents"] == 1


async def test_late_log_lines_are_added_once_the_window_closes(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet, summary = await cpu_incident(api, db_session)
    await push_logs(
        api,
        fleet.tokens["web-1"],
        [log_entry("after", message="OOM killer: killed python3", at=NOW + timedelta(seconds=40))],
    )

    await evaluate_all(db_session, now=NOW + timedelta(minutes=3))

    incident = (await api.get(f"/api/v1/incidents/{summary['id']}")).json()
    assert incident["logs_complete"] is True
    assert [line["message"] for line in incident["logs"]] == [
        "worker timeout",
        "OOM killer: killed python3",
    ]


async def test_incident_cannot_be_deleted_before_a_person_reviews_it(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    _, summary = await cpu_incident(api, db_session)
    url = f"/api/v1/incidents/{summary['id']}"

    refused = await api.delete(url)
    assert refused.status_code == 409
    assert (await api.post(f"{url}/review", json={"note": ""})).status_code == 422

    reviewed = await api.post(f"{url}/review", json={"note": "Batch job, moved to night."})
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "reviewed"
    assert reviewed.json()["review_note"] == "Batch job, moved to night."
    assert (await api.post(f"{url}/review", json={"note": "again"})).status_code == 409

    assert (await api.delete(url)).status_code == 204
    assert (await api.get(url)).status_code == 404


async def test_database_refuses_to_delete_an_unreviewed_incident(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await cpu_incident(api, db_session)
    incident = await db_session.scalar(select(Incident))
    assert incident is not None

    await db_session.delete(incident)
    with pytest.raises(DBAPIError, match="has not been reviewed"):
        await db_session.flush()
    await db_session.rollback()


async def test_incident_outlives_its_server_and_expired_telemetry(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet, summary = await cpu_incident(api, db_session)

    await purge_old_data(db_session, metrics_days=0, logs_days=0, now=NOW + timedelta(days=30))
    assert (await api.delete(f"/api/v1/servers/{fleet.ids['web-1']}")).status_code == 204

    incident = (await api.get(f"/api/v1/incidents/{summary['id']}")).json()
    assert incident["server_id"] is None and incident["server_name"] == "web-1"
    assert incident["context"]["cpu"]["percent"] == 97
    assert len(incident["logs"]) == 1
