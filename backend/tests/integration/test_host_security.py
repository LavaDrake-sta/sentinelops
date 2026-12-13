"""Host security: state diffs, auth events, the three security rules, the read API."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.engine import evaluate_all
from tests.integration.factories import metrics_batch
from tests.integration.test_alert_engine import Fleet
from tests.integration.test_ingestion import bearer

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
KEY_A = hashlib.sha256(b"ssh-ed25519 AAAA adi").hexdigest()
KEY_B = hashlib.sha256(b"ssh-ed25519 AAAA adi\nssh-rsa BBBB attacker").hexdigest()


def state(
    *,
    ports: tuple[int, ...] = (22, 443),
    keys: str = KEY_A,
    sessions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "sessions": sessions or [],
        "listening": [
            {"protocol": "tcp", "address": "0.0.0.0", "port": p, "pid": None, "process": None}  # noqa: S104
            for p in ports
        ],
        "files": [
            {"path": "/etc/passwd", "status": "ok", "sha256": "a" * 64, "size_bytes": 900},
            {"path": "/etc/shadow", "status": "unreadable"},
            {
                "path": "/home/adi/.ssh/authorized_keys",
                "status": "ok",
                "sha256": keys,
                "size_bytes": 80,
            },
        ],
    }


async def report_state(fleet: Fleet, name: str, at: datetime, security: dict[str, Any]) -> None:
    response = await fleet.api.post(
        "/api/agent/v1/metrics",
        json=metrics_batch([at], machine_id=f"machine-{name}-0001", security=security),
        headers=bearer(fleet.tokens[name]),
    )
    assert response.status_code == 202, response.text


def failed_login(i: int, ip: str, at: datetime, user: str = "root") -> dict[str, Any]:
    return {
        "kind": "login_failed",
        "occurred_at": at.isoformat(),
        "user": user,
        "source_ip": ip,
        "message": f"Failed password for {user} from {ip} port {40000 + i} ssh2",
        "dedup_key": hashlib.sha256(f"{ip}{i}{at}".encode()).hexdigest()[:40],
    }


async def push_events(fleet: Fleet, name: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    response = await fleet.api.post(
        "/api/agent/v1/security-events", json={"events": events}, headers=bearer(fleet.tokens[name])
    )
    assert response.status_code == 202, response.text
    return response.json()


async def test_first_state_is_the_baseline_then_changes_become_events(api: AsyncClient) -> None:
    fleet = Fleet(api)
    server_id = await fleet.add("web-1")
    await report_state(fleet, "web-1", NOW - timedelta(minutes=2), state())

    baseline = (
        await api.get("/api/v1/security/events", params={"server_id": str(server_id)})
    ).json()
    assert baseline["items"] == []  # nothing is "new" on the first report

    session = {
        "user": "ec2-user",
        "terminal": "pts/0",
        "host": "198.51.100.4",
        "started_at": NOW.isoformat(),
    }
    await report_state(
        fleet, "web-1", NOW, state(ports=(22, 443, 4444), keys=KEY_B, sessions=[session])
    )
    # A late, older state must not be compared "backwards".
    await report_state(fleet, "web-1", NOW - timedelta(minutes=1), state())

    events = (
        await api.get("/api/v1/security/events", params={"server_id": str(server_id)})
    ).json()["items"]
    by_kind = {e["kind"]: e for e in events}
    assert set(by_kind) == {"session_opened", "port_opened", "file_changed"}
    assert by_kind["port_opened"]["resource"] == "tcp/4444"
    assert by_kind["file_changed"]["resource"] == "/home/adi/.ssh/authorized_keys"
    assert by_kind["session_opened"]["source_ip"] == "198.51.100.4"

    overview = (await api.get(f"/api/v1/servers/{server_id}/security")).json()
    assert [s["port"] for s in overview["listening"]] == [22, 443, 4444]
    assert overview["recent_ports"] == ["tcp/4444"]
    assert overview["recent_files"] == ["/home/adi/.ssh/authorized_keys"]
    assert overview["sessions"][0]["user"] == "ec2-user"


async def test_brute_force_names_the_address_and_pins_the_events(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    await api.post(
        "/api/v1/alert-rules",
        json={
            "name": "brute force",
            "metric": "failed_logins",
            "comparison": "gt",
            "threshold": 10,
            "duration_seconds": 300,
            "severity": "critical",
            "cooldown_seconds": 0,
        },
    )
    await report_state(fleet, "web-1", NOW - timedelta(minutes=1), state())
    attempts = [
        failed_login(i, "203.0.113.7", NOW - timedelta(seconds=10 * i), user=u)
        for i, u in enumerate(["root", "admin", "oracle"] * 4)
    ]
    first = await push_events(fleet, "web-1", attempts)
    again = await push_events(fleet, "web-1", attempts)  # agent retry: no duplicates
    await push_events(fleet, "web-1", [failed_login(99, "198.51.100.20", NOW)])  # one typo

    report = await evaluate_all(db_session, now=NOW)

    assert (first["accepted"], again["duplicates"]) == (12, 12)
    assert [a.title for a in report.opened] == ["web-1: 12 failed logins from 203.0.113.7 in 5 min"]
    alert = (await api.get("/api/v1/alerts")).json()["items"][0]
    assert alert["resource_key"] == "203.0.113.7"
    assert alert["details"]["users_tried"] == ["admin", "oracle", "root"]
    incident = (await api.get(f"/api/v1/incidents/{alert['incident_id']}")).json()
    pinned = incident["context"]["security"]["events"]
    assert len(pinned) == 13 and pinned[0]["kind"] == "login_failed"


async def test_new_port_and_changed_keys_raise_alerts_and_the_filter_ignores_known_ports(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    for body in (
        {
            "name": "new port",
            "metric": "new_listening_port",
            "severity": "warning",
            "duration_seconds": 3600,
            "resource_filter": "tcp/4*",
        },
        {
            "name": "files",
            "metric": "sensitive_file_changed",
            "severity": "critical",
            "duration_seconds": 3600,
        },
    ):
        assert (await api.post("/api/v1/alert-rules", json=body)).status_code == 201
    await report_state(fleet, "web-1", NOW - timedelta(minutes=2), state())
    await report_state(fleet, "web-1", NOW, state(ports=(22, 443, 4444, 8080), keys=KEY_B))

    report = await evaluate_all(db_session, now=NOW)

    assert sorted(a.title for a in report.opened) == [
        "web-1: /home/adi/.ssh/authorized_keys changed",
        "web-1: new listening port 4444",  # 8080 does not match tcp/4*
    ]
    # An hour later the alerts resolve; the incidents stay for review.
    later = await evaluate_all(db_session, now=NOW + timedelta(hours=1, minutes=1))
    assert len(later.resolved) == 2
    pending = (await api.get("/api/v1/incidents", params={"status": "pending_review"})).json()
    assert pending["total"] == 2


async def test_event_feed_filters_and_pages_and_the_fleet_view_ranks_addresses(
    api: AsyncClient,
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    await fleet.add("web-2")
    await push_events(
        fleet,
        "web-1",
        [failed_login(i, "203.0.113.7", NOW - timedelta(seconds=i)) for i in range(5)],
    )
    await push_events(
        fleet,
        "web-2",
        [failed_login(i, "203.0.113.7", NOW - timedelta(seconds=i)) for i in range(3)],
    )
    await push_events(fleet, "web-2", [failed_login(50, "192.0.2.1", NOW)])

    page1 = (
        await api.get("/api/v1/security/events", params={"source_ip": "203.0.113.7", "limit": 5})
    ).json()
    page2 = (
        await api.get(
            "/api/v1/security/events",
            params={"source_ip": "203.0.113.7", "limit": 5, "cursor": page1["next_cursor"]},
        )
    ).json()
    summary = (await api.get("/api/v1/security/summary")).json()

    assert len(page1["items"]) == 5 and len(page2["items"]) == 3 and page2["next_cursor"] is None
    assert summary["top_sources"][0] == {
        "source_ip": "203.0.113.7",
        "failures": 8,
        "servers": 2,
        "users_tried": ["root"],
        "last_seen": summary["top_sources"][0]["last_seen"],
    }
    assert summary["counts"]["login_failed"] == 9


async def test_malformed_security_events_are_rejected(api: AsyncClient) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    bad = failed_login(1, "not-an-ip", NOW)

    response = await api.post(
        "/api/agent/v1/security-events",
        json={"events": [bad]},
        headers=bearer(fleet.tokens["web-1"]),
    )

    assert response.status_code == 422


async def test_a_session_whose_start_time_jitters_is_still_one_session(api: AsyncClient) -> None:
    fleet = Fleet(api)
    server_id = await fleet.add("web-1")
    start = NOW.replace(second=10) - timedelta(minutes=30)

    def with_session(started: datetime) -> dict[str, Any]:
        return state(
            sessions=[
                {
                    "user": "ec2-user",
                    "terminal": "pts/0",
                    "host": "198.51.100.4",
                    "started_at": started.isoformat(),
                }
            ]
        )

    await report_state(fleet, "web-1", NOW - timedelta(seconds=30), with_session(start))
    await report_state(
        fleet, "web-1", NOW - timedelta(seconds=15), with_session(start + timedelta(seconds=2))
    )
    await report_state(fleet, "web-1", NOW, state())  # logged out

    events = (await api.get("/api/v1/security/events", params={"server_id": str(server_id)})).json()
    assert [e["kind"] for e in events["items"]] == ["session_closed"]
