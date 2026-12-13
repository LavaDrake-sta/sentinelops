"""The Agents page: problems first, everything fine hidden by default, one agent in depth."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alerts import Alert
from app.models.enums import AlertKind, ServerStatus, Severity
from app.models.server import Server
from app.services.fleet_agents import list_agents
from tests.integration.factories import metrics_batch
from tests.integration.test_alert_engine import Fleet
from tests.integration.test_ingestion import bearer

pytestmark = pytest.mark.integration

SCOPE = {
    "interval_seconds": 15,
    "services": ["nginx.service", "cron.service"],
    "processes": ["nginx"],
    "journald": True,
    "log_files": ["/var/log/nginx/error.log"],
    "security": True,
    "auth_events": True,
    "watched_files": ["/etc/passwd", "/etc/shadow"],
}


async def report(
    fleet: Fleet,
    name: str,
    *,
    version: str = "0.6.0",
    scope: dict[str, Any] | None = SCOPE,
    delivery: dict[str, int] | None = None,
    count: int = 1,
    **snap: Any,
) -> None:
    now = datetime.now(UTC)
    times = [now - timedelta(seconds=15 * i) for i in range(count)]
    batch = metrics_batch(times, machine_id=f"machine-{name}-0001", **snap)
    batch["agent"]["agent_version"] = version
    if scope is not None:
        batch["agent"]["scope"] = scope
    if delivery is not None:
        batch["agent"]["delivery"] = delivery
    response = await fleet.api.post(
        "/api/agent/v1/metrics", json=batch, headers=bearer(fleet.tokens[name])
    )
    assert response.status_code == 202, response.text


async def fleet_with_problems(api: AsyncClient, db_session: AsyncSession) -> Fleet:
    fleet = Fleet(api)
    for name in ("web-1", "web-2", "web-3", "web-4"):
        await fleet.add(name)
    await report(fleet, "web-1", count=20)  # fine
    await report(fleet, "web-2", version="0.5.0", scope=None, count=20)  # old agent
    await report(fleet, "web-3", count=20, delivery={"dropped_snapshots": 12})
    await report(fleet, "web-4", count=20, nginx_active=False)
    await api.post("/api/v1/servers", json={"name": "db-1"})  # never got an agent
    await db_session.execute(
        update(Server).where(Server.id == fleet.ids["web-3"]).values(status=ServerStatus.OFFLINE)
    )
    db_session.add(
        Alert(
            kind=AlertKind.SYSTEM,
            server_id=fleet.ids["web-4"],
            dedup_key="test:web-4:nginx",
            severity=Severity.CRITICAL,
            title="web-4 nginx.service: service is down",
            resource_key="nginx.service",
        )
    )
    await db_session.commit()
    return fleet


async def test_by_default_only_what_needs_a_person_and_worst_first(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await fleet_with_problems(api, db_session)

    page = (await api.get("/api/v1/agents")).json()

    assert page["summary"] == {
        "total": 5,
        "ok": 2,  # web-1, and web-2 (only "outdated", which is not urgent)
        "needs_attention": 2,
        "not_reporting": 1,
        "no_agent": 1,
        "newest_version": "0.6.0",
    }
    names = [row["server_name"] for row in page["items"]]
    assert set(names) == {"web-3", "web-4"}  # the healthy ones are not in the way
    web3 = next(r for r in page["items"] if r["server_name"] == "web-3")
    kinds = [i["kind"] for i in web3["issues"]]
    assert kinds[0] == "not_reporting"  # critical first
    assert "data_lost" in kinds
    web4 = next(r for r in page["items"] if r["server_name"] == "web-4")
    assert web4["issues"][0]["text"] == "web-4 nginx.service: service is down"


async def test_other_views_and_search(api: AsyncClient, db_session: AsyncSession) -> None:
    await fleet_with_problems(api, db_session)

    everything = (await api.get("/api/v1/agents", params={"view": "all"})).json()
    assert everything["total"] == 5
    outdated = (await api.get("/api/v1/agents", params={"view": "outdated"})).json()
    assert [r["server_name"] for r in outdated["items"]] == ["web-2"]
    assert outdated["items"][0]["issues"][0]["text"] == (
        "Agent 0.5.0; the newest in the fleet is 0.6.0"
    )
    silent = (await api.get("/api/v1/agents", params={"view": "not_reporting"})).json()
    assert {r["server_name"] for r in silent["items"]} == {"web-3", "db-1"}
    # Case-insensitive, on the name, host name, address or group. (Every test agent's
    # host name is web-1.internal, so search for a name that is not in it.)
    found = (await api.get("/api/v1/agents", params={"view": "all", "q": "WEB-4"})).json()
    assert [r["server_name"] for r in found["items"]] == ["web-4"]
    paged = (await api.get("/api/v1/agents", params={"view": "all", "limit": 2})).json()
    assert len(paged["items"]) == 2 and paged["total"] == 5


async def test_late_reports_are_measured_against_the_agents_own_interval(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    # One report now, plus two back-filled from before the agent was installed: those
    # are history, not reporting, and must not count (regression: "14 of 9").
    await report(fleet, "web-1", count=3)

    later = datetime.now(UTC) + timedelta(minutes=10)
    page = await list_agents(db_session, view="all", now=later)

    row = page.items[0]
    assert row.reporting.received == 1
    assert row.reporting.expected == 40  # 10 minutes since enrollment / 15 s
    assert row.issues[0].kind == "late_reports"
    assert row.issues[0].text == "Only 1 of 40 reports in the last 15 minutes"


async def test_one_agent_in_depth(api: AsyncClient, db_session: AsyncSession) -> None:
    fleet = await fleet_with_problems(api, db_session)

    detail = (await api.get(f"/api/v1/agents/{fleet.ids['web-4']}")).json()

    assert detail["row"]["watching"] == {
        "services": 2,
        "processes": 1,
        "log_sources": 2,  # journald + one file
        "watched_files": 2,
    }
    services = {s["name"]: s for s in detail["services"]}
    assert services["nginx.service"] == {"name": "nginx.service", "state": "failed", "ok": False}
    assert services["cron.service"]["state"] is None  # watched, but not in the last report
    assert detail["processes"] == [{"name": "nginx", "running": True, "instances": 3}]
    assert detail["log_files"] == ["/var/log/nginx/error.log"] and detail["journald"] is True
    assert [a["title"] for a in detail["alerts"]] == ["web-4 nginx.service: service is down"]

    old = (await api.get(f"/api/v1/agents/{fleet.ids['web-2']}")).json()
    assert old["row"]["watching"] is None  # 0.5 does not say; shown from what it reports
    assert [s["name"] for s in old["services"]] == ["nginx.service"]

    missing = await api.get(f"/api/v1/agents/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_viewers_can_see_the_agents(
    api: AsyncClient,
    as_role,  # type: ignore[no-untyped-def]
) -> None:
    viewer = await as_role("viewer")
    assert (await viewer.get("/api/v1/agents")).status_code == 200


async def test_a_watched_pattern_is_shown_through_the_files_it_matched(api: AsyncClient) -> None:
    fleet = Fleet(api)
    server_id = await fleet.add("web-1")
    scope = {
        **SCOPE,
        "watched_files": ["/etc/passwd", "/home/*/.ssh/authorized_keys", "/srv/*.key"],
    }
    security = {
        "collected_at": datetime.now(UTC).isoformat(),
        "sessions": [],
        "listening": [],
        "files": [
            {"path": "/etc/passwd", "status": "ok", "sha256": "1" * 64, "size_bytes": 10},
            {
                "path": "/home/ec2-user/.ssh/authorized_keys",
                "status": "ok",
                "sha256": "2" * 64,
                "size_bytes": 10,
            },
        ],
    }
    await report(fleet, "web-1", scope=scope, security=security)

    detail = (await api.get(f"/api/v1/agents/{server_id}")).json()

    assert [f["path"] for f in detail["watched_files"]] == [
        "/etc/passwd",
        "/srv/*.key",  # matched nothing: listed itself, so the gap is visible
        "/home/ec2-user/.ssh/authorized_keys",  # the pattern's match, not the pattern
    ]
