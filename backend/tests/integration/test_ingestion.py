"""Phase 5 end to end: onboarding, agent auth, ingestion, and the dashboard reads."""

import subprocess
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AuditLog
from app.services.monitoring import mark_offline_servers, purge_old_data
from tests.integration.factories import every_15s, log_entry, metrics_batch

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)


async def new_server(api: AsyncClient, name: str = "web-1", **extra: Any) -> dict[str, Any]:
    response = await api.post("/api/v1/servers", json={"name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


async def issue_token(api: AsyncClient, server_id: str) -> str:
    response = await api.post(f"/api/v1/servers/{server_id}/agent-token")
    assert response.status_code == 201, response.text
    return response.json()["token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def push(api: AsyncClient, token: str, payload: dict[str, Any]) -> Any:
    return await api.post("/api/agent/v1/metrics", json=payload, headers=bearer(token))


# ---------------------------------------------------------------- onboarding + first data


async def test_register_server_issue_token_and_receive_first_metrics(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    server = await new_server(api)
    response = await api.post(f"/api/v1/servers/{server['id']}/agent-token")
    body = response.json()
    token = body["token"]

    assert token.startswith("sk_agent_")
    assert body["install_command"].startswith("curl -fsSL https://ops.example.com/api/install.sh")
    assert token in body["install_command"]
    # Only the hash is stored.
    stored = await db_session.scalar(text("SELECT token_hash FROM agents"))
    assert stored != token and len(stored) == 64

    result = await push(api, token, metrics_batch(every_15s(NOW - timedelta(minutes=1), 4)))

    assert result.status_code == 202, result.text
    assert result.json() == {"accepted": 4, "duplicates": 0}
    after = (await api.get(f"/api/v1/servers/{server['id']}")).json()
    assert after["status"] == "healthy"  # was "pending"
    assert after["agent"]["hostname"] == "web-1.internal"
    assert after["agent"]["agent_version"] == "0.2.0"
    assert after["agent"]["last_seen_at"] is not None


async def test_resent_batch_is_not_stored_twice(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    payload = metrics_batch(every_15s(NOW - timedelta(minutes=1), 3))

    await push(api, token, payload)
    again = await push(api, token, payload)

    assert again.json() == {"accepted": 0, "duplicates": 3}


async def test_latest_state_shows_most_recent_snapshot(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    await push(api, token, metrics_batch([NOW - timedelta(seconds=30)], cpu=10))
    await push(api, token, metrics_batch([NOW - timedelta(seconds=15)], cpu=77, nginx_active=False))

    latest = (await api.get(f"/api/v1/servers/{server['id']}/latest")).json()

    assert latest["cpu"]["percent"] == 77
    assert latest["disks"][0]["mountpoint"] == "/"
    assert latest["services"][0]["active_state"] == "failed"
    assert latest["processes"][0]["instance_count"] == 3


async def test_latest_state_before_any_data(api: AsyncClient) -> None:
    server = await new_server(api)

    latest = (await api.get(f"/api/v1/servers/{server['id']}/latest")).json()

    assert latest["collected_at"] is None and latest["cpu"] is None


async def test_time_series_is_bucketed(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    start = (NOW - timedelta(minutes=10)).replace(second=0)
    # 8 snapshots = two full minutes: CPU 10 in the first minute, 30 in the second.
    times = every_15s(start, 8)
    await push(api, token, metrics_batch(times[:4], cpu=10))
    await push(api, token, metrics_batch(times[4:], cpu=30))

    cpu = (
        await api.get(
            f"/api/v1/servers/{server['id']}/timeseries", params={"metric": "cpu", "range": "1h"}
        )
    ).json()
    net = (
        await api.get(f"/api/v1/servers/{server['id']}/timeseries", params={"metric": "network"})
    ).json()

    assert cpu["bucket_seconds"] == 60
    assert [p["v"] for p in cpu["series"][0]["points"]] == [10.0, 30.0]
    assert {s["name"] for s in net["series"]} == {"sent", "received"}
    assert net["unit"] == "bytes_per_second"


# ---------------------------------------------------------------- agent authentication


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic x"}]
)
async def test_ingestion_requires_a_valid_agent_token(
    api: AsyncClient, headers: dict[str, str]
) -> None:
    response = await api.post("/api/agent/v1/metrics", json=metrics_batch([NOW]), headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_rotating_a_token_revokes_the_old_one(api: AsyncClient) -> None:
    server = await new_server(api)
    old = await issue_token(api, server["id"])
    new = await issue_token(api, server["id"])

    assert (await push(api, old, metrics_batch([NOW]))).status_code == 401
    assert (await push(api, new, metrics_batch([NOW]))).status_code == 202


async def test_invalid_payload_is_rejected(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])

    response = await push(api, token, metrics_batch([NOW], cpu=250))

    assert response.status_code == 422


# ---------------------------------------------------------------- one agent per server


async def test_same_token_on_a_second_machine_is_rejected_and_alerted(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    await push(
        api, token, metrics_batch([NOW - timedelta(seconds=15)], machine_id="machine-original")
    )

    clone = await push(api, token, metrics_batch([NOW], machine_id="machine-cloned-vm"))

    assert clone.status_code == 409
    assert clone.json()["error"]["code"] == "agent_duplicated"
    alert = await db_session.scalar(select(Alert))
    assert alert is not None
    assert alert.kind == "system" and alert.severity == "critical"
    assert alert.details["rejected_machine_id"] == "machine-cloned-vm"
    # A second rejected attempt does not open a second alert.
    await push(api, token, metrics_batch([NOW], machine_id="machine-cloned-vm"))
    assert await db_session.scalar(text("SELECT count(*) FROM alerts")) == 1


async def test_one_machine_cannot_report_as_two_servers(api: AsyncClient) -> None:
    a = await new_server(api, "web-1")
    b = await new_server(api, "web-2")
    token_a = await issue_token(api, a["id"])
    token_b = await issue_token(api, b["id"])
    await push(api, token_a, metrics_batch([NOW], machine_id="machine-shared"))

    response = await push(api, token_b, metrics_batch([NOW], machine_id="machine-shared"))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "agent_duplicated"


# ---------------------------------------------------------------- self-enrollment


async def create_join_token(api: AsyncClient, **body: Any) -> dict[str, Any]:
    response = await api.post("/api/v1/enrollment-tokens", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def enroll(api: AsyncClient, join_token: str, machine: str, host: str = "ip-10-0-1-5") -> Any:
    return await api.post(
        "/api/agent/v1/enroll",
        json={
            "join_token": join_token,
            "hostname": host,
            "machine_id": machine,
            "platform": "Linux",
        },
    )


async def test_join_token_enrolls_new_machines_into_the_group(api: AsyncClient) -> None:
    group = (await api.post("/api/v1/server-groups", json={"name": "my-app"})).json()
    join = await create_join_token(
        api, group_id=group["id"], environment="staging", labels={"role": "web"}, max_uses=3
    )
    assert "--join-token" in join["install_command"]

    first = await enroll(api, join["token"], "machine-0001", "ip-10-0-1-5")
    second = await enroll(api, join["token"], "machine-0002", "ip-10-0-1-5")  # same hostname

    assert first.status_code == 201, first.text
    assert second.json()["server_name"].startswith("ip-10-0-1-5-")  # de-duplicated name
    agent_token = first.json()["agent_token"]
    assert (
        await push(api, agent_token, metrics_batch([NOW], machine_id="machine-0001"))
    ).status_code == 202

    servers = (await api.get("/api/v1/servers", params={"group_id": group["id"]})).json()
    assert servers["total"] == 2
    assert all(
        s["environment"] == "staging" and s["labels"] == {"role": "web"} for s in servers["items"]
    )
    tokens = (await api.get("/api/v1/enrollment-tokens")).json()
    assert tokens[0]["use_count"] == 2 and "token" not in tokens[0]


async def test_join_token_limits(api: AsyncClient) -> None:
    join = await create_join_token(api, max_uses=1)
    assert (await enroll(api, join["token"], "machine-0001")).status_code == 201

    used_up = await enroll(api, join["token"], "machine-0002")
    assert used_up.status_code == 401

    revoked = await create_join_token(api)
    await api.delete(f"/api/v1/enrollment-tokens/{revoked['id']}")
    assert (await enroll(api, revoked["token"], "machine-0003")).status_code == 401


async def test_already_enrolled_machine_is_refused_without_using_up_the_token(
    api: AsyncClient,
) -> None:
    join = await create_join_token(api, max_uses=5)
    await enroll(api, join["token"], "machine-0001")

    again = await enroll(api, join["token"], "machine-0001")

    assert again.status_code == 409
    tokens = (await api.get("/api/v1/enrollment-tokens")).json()
    assert tokens[0]["use_count"] == 1


async def test_enrollment_is_audited(api: AsyncClient, db_session: AsyncSession) -> None:
    join = await create_join_token(api)
    await enroll(api, join["token"], "machine-0001")

    rows = (
        await db_session.execute(
            select(AuditLog.action, AuditLog.actor_label)
            .where(~AuditLog.action.startswith("auth."))
            .order_by(AuditLog.id)
        )
    ).all()

    assert [tuple(r) for r in rows] == [
        ("enrollment_token.create", "admin@example.com"),  # the signed-in admin
        ("server.enrolled", "ip-10-0-1-5"),  # the enrolling machine
    ]


# ---------------------------------------------------------------- logs


async def push_logs(api: AsyncClient, token: str, entries: list[dict[str, Any]]) -> Any:
    return await api.post("/api/agent/v1/logs", json={"entries": entries}, headers=bearer(token))


async def test_logs_are_stored_deduplicated_filtered_and_searchable(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    entries = [
        log_entry("1", level="warning", message="disk almost full on /var"),
        log_entry("2", level="error", message="upstream timed out while reading response"),
        log_entry("3", level="critical", message="Out of memory: Killed process 4242 (python3)"),
        log_entry(
            "4",
            level="error",
            message="החיבור למסד הנתונים נכשל",
            source="file",
            source_name="/var/log/app/app.log",
        ),
    ]

    first = await push_logs(api, token, entries)
    resend = await push_logs(api, token, entries[:2])
    base = f"/api/v1/servers/{server['id']}/logs"
    all_logs = (await api.get(base)).json()
    errors_up = (await api.get(base, params={"level": "error"})).json()
    from_files = (await api.get(base, params={"source": "file"})).json()
    search = (await api.get(base, params={"q": "upstream"})).json()
    hebrew = (await api.get(base, params={"q": "נכשל"})).json()

    assert first.json() == {"accepted": 4, "duplicates": 0}
    assert resend.json() == {"accepted": 0, "duplicates": 2}
    assert len(all_logs["items"]) == 4
    assert {e["level"] for e in errors_up["items"]} == {"error", "critical"}
    assert [e["source_name"] for e in from_files["items"]] == ["/var/log/app/app.log"]
    assert [e["message"] for e in search["items"]] == ["upstream timed out while reading response"]
    assert len(hebrew["items"]) == 1


async def test_long_log_messages_are_truncated(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])

    await push_logs(api, token, [log_entry("1", message="x" * 20_000)])

    item = (await api.get(f"/api/v1/servers/{server['id']}/logs")).json()["items"][0]
    assert len(item["message"]) == 8192


async def test_logs_are_newest_first_by_log_time_with_cursor_paging(api: AsyncClient) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    base_time = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)
    # Shipped newest-first (as after an outage) and with two lines in the same second:
    # the order must follow logged_at, with id only breaking the tie.
    times = {0: 0, 1: 60, 2: 60, 3: 120, 4: 180}
    entries = [
        log_entry(str(i), message=f"line {i}", at=base_time + timedelta(seconds=times[i]))
        for i in reversed(range(5))
    ]
    await push_logs(api, token, entries)
    base = f"/api/v1/servers/{server['id']}/logs"

    page1 = (await api.get(base, params={"limit": 2})).json()
    page2 = (await api.get(base, params={"limit": 2, "cursor": page1["next_cursor"]})).json()
    page3 = (await api.get(base, params={"limit": 2, "cursor": page2["next_cursor"]})).json()

    seen = [e["message"] for p in (page1, page2, page3) for e in p["items"]]
    assert seen[0] == "line 4" and seen[1] == "line 3" and seen[-1] == "line 0"
    assert sorted(seen[2:4]) == ["line 1", "line 2"]
    assert len(set(seen)) == 5
    assert page3["next_cursor"] is None


async def test_invalid_logs_cursor_is_a_clear_400(api: AsyncClient) -> None:
    server = await new_server(api)
    response = await api.get(f"/api/v1/servers/{server['id']}/logs", params={"cursor": "garbage!"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


# ---------------------------------------------------------------- heartbeat + retention


async def test_silent_agent_marks_server_offline_and_data_revives_it(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    await push(api, token, metrics_batch([NOW]))

    changed = await mark_offline_servers(
        db_session, silent_for=timedelta(seconds=60), now=datetime.now(UTC) + timedelta(minutes=5)
    )
    offline = (await api.get(f"/api/v1/servers/{server['id']}")).json()["status"]
    await push(api, token, metrics_batch([NOW + timedelta(seconds=15)]))
    revived = (await api.get(f"/api/v1/servers/{server['id']}")).json()["status"]

    assert changed == ["web-1"]
    assert offline == "offline"
    assert revived == "healthy"


async def test_pending_server_is_not_marked_offline(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await new_server(api)

    assert await mark_offline_servers(db_session, silent_for=timedelta(seconds=60)) == []


async def test_retention_removes_old_metrics_and_logs(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    pushed = await push(api, token, metrics_batch([NOW - timedelta(days=10), NOW]))
    assert pushed.status_code == 202, pushed.text
    await push_logs(
        api, token, [log_entry("old", at=NOW - timedelta(days=30)), log_entry("new", at=NOW)]
    )

    removed = await purge_old_data(db_session, metrics_days=7, logs_days=14)

    assert removed == {"snapshots": 1, "logs": 1, "security_events": 0}
    assert await db_session.scalar(text("SELECT count(*) FROM cpu_metrics")) == 1  # cascade


# ---------------------------------------------------------------- fleet summary


async def test_fleet_summary_reports_degraded_groups(api: AsyncClient) -> None:
    group = (
        await api.post("/api/v1/server-groups", json={"name": "my-app", "min_healthy_servers": 2})
    ).json()
    servers = [await new_server(api, f"web-{i}", group_id=group["id"]) for i in (1, 2, 3)]
    token = await issue_token(api, servers[0]["id"])
    await push(api, token, metrics_batch([NOW]))  # only one of three is healthy

    summary = (await api.get("/api/v1/fleet/summary")).json()

    assert summary["servers"] == {
        "total": 3,
        "pending": 2,
        "healthy": 1,
        "warning": 0,
        "critical": 0,
        "offline": 0,
    }
    [my_app] = summary["groups"]
    assert my_app["servers"]["healthy"] == 1
    assert my_app["degraded"] is True


# ---------------------------------------------------------------- installer


async def test_install_script_is_served_with_this_api_url(api: AsyncClient) -> None:
    response = await api.get("/api/install.sh")
    script = response.text

    assert response.status_code == 200
    assert 'API_URL="https://ops.example.com"' in script
    assert "subdirectory=agent" in script
    assert "ProtectSystem=strict" in script
    assert "__" not in script.replace("__name__", "")  # every placeholder was filled
    bash_check = ["bash", "-n"]  # syntax check only, nothing is executed
    syntax = subprocess.run(bash_check, input=script, text=True, capture_output=True)  # noqa: ASYNC221, S603
    assert syntax.returncode == 0, syntax.stderr


# ---------------------------------------------------------------- live events


class RecordingHub:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def publish(self, event: dict[str, Any]) -> None:
        self.events.append(event)


async def test_dashboard_is_notified_of_new_data_and_status_changes(
    api: AsyncClient, app: Any
) -> None:
    hub = RecordingHub()
    app.state.hub = hub
    server = await new_server(api)
    token = await issue_token(api, server["id"])

    await push(api, token, metrics_batch([NOW - timedelta(seconds=15)]))  # pending -> healthy
    await push(api, token, metrics_batch([NOW]))  # stays healthy
    await push_logs(api, token, [log_entry("1")])

    sid = server["id"]
    assert hub.events == [
        {"type": "fleet.changed"},  # server created
        {"type": "server.metrics", "server_id": sid},
        {"type": "fleet.changed"},  # status changed
        {"type": "server.metrics", "server_id": sid},
        {"type": "server.logs", "server_id": sid},
    ]


async def test_fleet_vitals_has_the_latest_numbers_of_every_server(api: AsyncClient) -> None:
    a = await new_server(api, "web-1")
    b = await new_server(api, "web-2")
    await new_server(api, "never-reported")
    token_a = await issue_token(api, a["id"])
    token_b = await issue_token(api, b["id"])
    await push(
        api, token_a, metrics_batch([NOW - timedelta(seconds=15)], cpu=10, machine_id="machine-a")
    )
    await push(api, token_a, metrics_batch([NOW], cpu=80, disk=91, machine_id="machine-a"))
    await push(api, token_b, metrics_batch([NOW], cpu=5, memory=33, machine_id="machine-b"))

    vitals = {v["server_id"]: v for v in (await api.get("/api/v1/fleet/vitals")).json()}

    assert len(vitals) == 2
    assert vitals[a["id"]]["cpu_percent"] == 80
    assert vitals[a["id"]]["disk_max_percent"] == 91
    assert vitals[b["id"]]["memory_percent"] == 33


async def test_server_with_an_agent_and_data_can_be_deleted(api: AsyncClient) -> None:
    # Regression: the ORM used to set agents.server_id to NULL before the delete.
    server = await new_server(api)
    token = await issue_token(api, server["id"])
    await push(api, token, metrics_batch(every_15s(NOW - timedelta(minutes=1), 2)))

    assert (await api.delete(f"/api/v1/servers/{server['id']}")).status_code == 204
    assert (await api.get(f"/api/v1/servers/{server['id']}")).status_code == 404
    assert (await push(api, token, metrics_batch([NOW]))).status_code == 401
