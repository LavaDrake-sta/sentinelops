"""Controlled recovery: the four checks, exactly-once hand-out, results, expiry, audit."""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.audit import AuditLog
from app.models.enums import RecoveryStatus
from app.models.recovery import RecoveryAction
from app.services.recovery import CLAIM_SQL, NO_RESULT, NOT_PICKED_UP, expire_actions
from tests.integration.factories import metrics_batch
from tests.integration.test_alert_engine import Fleet
from tests.integration.test_ingestion import bearer

pytestmark = pytest.mark.integration

NGINX = "nginx.service"
OFFERS = {"restart_service": [NGINX], "health_check": [NGINX, "postgresql.service"]}


async def report(fleet: Fleet, name: str, offers: dict[str, Any] | None = OFFERS) -> None:
    batch = metrics_batch([datetime.now(UTC)], machine_id=f"machine-{name}-0001")
    if offers is not None:
        batch["agent"]["recovery"] = offers
    response = await fleet.api.post(
        "/api/agent/v1/metrics", json=batch, headers=bearer(fleet.tokens[name])
    )
    assert response.status_code == 202, response.text


async def allow(api: AsyncClient, server_id: uuid.UUID, *targets: tuple[str, str]) -> None:
    response = await api.put(
        f"/api/v1/servers/{server_id}/recovery",
        json={"enabled": True, "targets": [{"action_type": a, "target": t} for a, t in targets]},
    )
    assert response.status_code == 200, response.text


async def ready_server(api: AsyncClient, name: str = "web-1") -> tuple[Fleet, uuid.UUID]:
    fleet = Fleet(api)
    server_id = await fleet.add(name)
    await report(fleet, name)
    await allow(api, server_id, ("restart_service", NGINX), ("health_check", NGINX))
    return fleet, server_id


def restart(**extra: Any) -> dict[str, Any]:
    return {"action_type": "restart_service", "target": NGINX, "confirm": True, **extra}


async def claim(fleet: Fleet, name: str) -> list[dict[str, Any]]:
    response = await fleet.api.post(
        "/api/agent/v1/recovery/claim", headers=bearer(fleet.tokens[name])
    )
    assert response.status_code == 200, response.text
    commands: list[dict[str, Any]] = response.json()["commands"]
    return commands


def result(succeeded: bool = True, output: str = "active") -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "succeeded": succeeded,
        "exit_code": 0 if succeeded else 1,
        "output": output,
        "started_at": (now - timedelta(seconds=2)).isoformat(),
        "finished_at": now.isoformat(),
    }


async def test_restart_goes_from_request_to_result_and_is_audited(api: AsyncClient) -> None:
    fleet, server_id = await ready_server(api)

    queued = await api.post(f"/api/v1/servers/{server_id}/recovery/actions", json=restart())
    assert queued.status_code == 201, queued.text
    assert queued.json()["status"] == "queued"
    assert queued.json()["requested_by"] == "admin@example.com"

    commands = await claim(fleet, "web-1")
    assert [(c["action_type"], c["target"]) for c in commands] == [("restart_service", NGINX)]
    assert await claim(fleet, "web-1") == []  # handed out once

    done = await api.post(
        f"/api/agent/v1/recovery/{commands[0]['id']}/result",
        json=result(output="nginx.service: active (running)"),
        headers=bearer(fleet.tokens["web-1"]),
    )
    assert done.status_code == 204
    # The agent re-sends when a response is lost: harmless.
    again = await api.post(
        f"/api/agent/v1/recovery/{commands[0]['id']}/result",
        json=result(),
        headers=bearer(fleet.tokens["web-1"]),
    )
    assert again.status_code == 204

    overview = (await api.get(f"/api/v1/servers/{server_id}/recovery")).json()
    action = overview["actions"][0]
    assert action["status"] == "succeeded"
    assert action["output"] == "nginx.service: active (running)"
    assert overview["agent_offers"]["restart_service"] == [NGINX]

    trail = [e["action"] for e in (await api.get("/api/v1/audit")).json()["items"]]
    for step in ("recovery.request", "recovery.dispatched", "recovery.succeeded"):
        assert step in trail


async def test_every_layer_must_allow_the_action(api: AsyncClient) -> None:
    fleet = Fleet(api)
    server_id = await fleet.add("web-1")
    url = f"/api/v1/servers/{server_id}/recovery/actions"

    # 1. off by default
    await report(fleet, "web-1")
    off = await api.post(url, json=restart())
    assert off.status_code == 409 and "turned off" in off.json()["error"]["message"]

    # 2. on, but the target is not on the server's list
    await allow(api, server_id, ("health_check", NGINX))
    unlisted = await api.post(url, json=restart())
    assert unlisted.status_code == 409 and "not allowed" in unlisted.json()["error"]["message"]

    # 3. on the server's list, but the agent's local list does not offer it
    await allow(api, server_id, ("restart_service", "sshd.service"))
    agent_says_no = await api.post(url, json=restart(target="sshd.service"))
    assert agent_says_no.status_code == 409
    assert "local allowlist" in agent_says_no.json()["error"]["message"]

    # 4. an agent that offers nothing (older, or recovery off on the host)
    await allow(api, server_id, ("restart_service", NGINX))
    await report(fleet, "web-1", offers=None)
    old_agent = await api.post(url, json=restart())
    assert old_agent.status_code == 409 and "does not offer" in old_agent.json()["error"]["message"]

    # A change needs an explicit confirmation; nothing above was queued.
    await report(fleet, "web-1")
    unconfirmed = await api.post(url, json=restart(confirm=False))
    assert unconfirmed.status_code == 400
    assert (await api.get(f"/api/v1/servers/{server_id}/recovery")).json()["actions"] == []


async def test_injection_shaped_targets_are_refused_at_the_boundary(api: AsyncClient) -> None:
    fleet, server_id = await ready_server(api)
    for target in ("nginx; rm -rf /", "--force", "../../etc/passwd", "a b"):
        response = await api.post(
            f"/api/v1/servers/{server_id}/recovery/actions", json=restart(target=target)
        )
        assert response.status_code == 422, target
    bad_offer = metrics_batch([datetime.now(UTC)], machine_id="machine-web-1-0001")
    bad_offer["agent"]["recovery"] = {"restart_service": ["-x"]}
    rejected = await api.post(
        "/api/agent/v1/metrics", json=bad_offer, headers=bearer(fleet.tokens["web-1"])
    )
    assert rejected.status_code == 422


async def test_roles_viewer_sees_operator_runs_admin_configures(
    api: AsyncClient,
    as_role,  # type: ignore[no-untyped-def]
) -> None:
    _, server_id = await ready_server(api)
    viewer = await as_role("viewer")
    operator = await as_role("operator")
    url = f"/api/v1/servers/{server_id}/recovery"

    assert (await viewer.get(url)).status_code == 200
    assert (await viewer.post(f"{url}/actions", json=restart())).status_code == 403
    assert (await operator.put(url, json={"enabled": False, "targets": []})).status_code == 403
    assert (await operator.post(f"{url}/actions", json=restart())).status_code == 201


async def test_a_double_click_queues_one_action_and_cancel_only_while_waiting(
    api: AsyncClient,
) -> None:
    fleet, server_id = await ready_server(api)
    url = f"/api/v1/servers/{server_id}/recovery/actions"

    first = await api.post(url, json=restart())
    second = await api.post(url, json=restart())  # the database's unique index says no
    assert (first.status_code, second.status_code) == (201, 409)
    assert "already waiting" in second.json()["error"]["message"]
    action_id = first.json()["id"]

    cancelled = await api.post(f"/api/v1/recovery/actions/{action_id}/cancel")
    assert cancelled.json()["status"] == "cancelled"
    assert await claim(fleet, "web-1") == []  # a cancelled action is never handed out

    running = (await api.post(url, json=restart())).json()
    await claim(fleet, "web-1")
    too_late = await api.post(f"/api/v1/recovery/actions/{running['id']}/cancel")
    assert too_late.status_code == 409


async def test_an_agent_cannot_claim_or_answer_for_another_server(api: AsyncClient) -> None:
    fleet, server_id = await ready_server(api)
    await fleet.add("web-2")
    await report(fleet, "web-2")
    action = (
        await api.post(f"/api/v1/servers/{server_id}/recovery/actions", json=restart())
    ).json()

    assert await claim(fleet, "web-2") == []
    forged = await api.post(
        f"/api/agent/v1/recovery/{action['id']}/result",
        json=result(),
        headers=bearer(fleet.tokens["web-2"]),
    )
    assert forged.status_code == 404


async def test_two_claims_at_the_same_moment_never_get_the_same_action() -> None:
    """SKIP LOCKED with two real connections and committed rows (the API fixtures share
    one rolled-back transaction, which cannot show concurrency)."""
    engine = create_async_engine(os.environ["DATABASE_URL"])
    server_id = uuid.uuid4()
    try:
        async with engine.begin() as setup:
            await setup.execute(
                text("INSERT INTO servers (id, name) VALUES (:id, :name)"),
                {"id": server_id, "name": f"claim-test-{server_id.hex[:8]}"},
            )
            for target in ("a.service", "b.service"):
                await setup.execute(
                    text(
                        "INSERT INTO recovery_actions (id, server_id, action_type, target, "
                        "expires_at) VALUES (:id, :s, 'health_check', :t, now() + interval '5 min')"
                    ),
                    {"id": uuid.uuid4(), "s": server_id, "t": target},
                )
        params = {"server_id": server_id, "limit": 1}
        async with engine.connect() as first, engine.connect() as second:
            await first.begin()
            await second.begin()
            got_first = (await first.execute(CLAIM_SQL, params)).all()  # holds its row lock
            got_second = await asyncio.wait_for(second.execute(CLAIM_SQL, params), timeout=5)
            got_second_rows = got_second.all()  # did not wait for `first`
            third = (await second.execute(CLAIM_SQL, params)).all()  # nothing left to take
            await first.commit()
            await second.commit()
        assert {r.target for r in got_first} ^ {r.target for r in got_second_rows} == {
            "a.service",
            "b.service",
        }
        assert third == []
    finally:
        async with engine.begin() as cleanup:  # cascades to the actions
            await cleanup.execute(text("DELETE FROM servers WHERE id = :id"), {"id": server_id})
        await engine.dispose()


async def test_expiry_closes_what_can_no_longer_happen(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet, server_id = await ready_server(api)
    url = f"/api/v1/servers/{server_id}/recovery/actions"
    await api.post(url, json=restart())
    taken = (await claim(fleet, "web-1"))[0]
    waiting = (await api.post(url, json={"action_type": "health_check", "target": NGINX})).json()

    later = datetime.now(UTC) + timedelta(minutes=10)
    servers = await expire_actions(db_session, result_deadline=timedelta(minutes=3), now=later)
    assert servers == [server_id]

    rows = {
        str(a.id): a
        for a in (
            await db_session.scalars(
                select(RecoveryAction).execution_options(populate_existing=True)
            )
        ).all()
    }
    assert rows[waiting["id"]].status is RecoveryStatus.EXPIRED
    assert rows[waiting["id"]].output == NOT_PICKED_UP
    assert rows[taken["id"]].status is RecoveryStatus.EXPIRED
    assert rows[taken["id"]].output == NO_RESULT

    # The agent's result arrives late: it is the truth about what ran, so it wins.
    late = await api.post(
        f"/api/agent/v1/recovery/{taken['id']}/result",
        json=result(succeeded=False, output="Job for nginx.service failed"),
        headers=bearer(fleet.tokens["web-1"]),
    )
    assert late.status_code == 204
    overview = (await api.get(f"/api/v1/servers/{server_id}/recovery")).json()
    assert {a["id"]: a["status"] for a in overview["actions"]}[taken["id"]] == "failed"

    expired = await db_session.scalars(
        select(AuditLog).where(AuditLog.action == "recovery.expired")
    )
    assert len(expired.all()) == 2


async def test_turning_recovery_off_cancels_what_is_waiting(api: AsyncClient) -> None:
    fleet, server_id = await ready_server(api)
    action = (
        await api.post(f"/api/v1/servers/{server_id}/recovery/actions", json=restart())
    ).json()

    await api.put(f"/api/v1/servers/{server_id}/recovery", json={"enabled": False, "targets": []})

    overview = (await api.get(f"/api/v1/servers/{server_id}/recovery")).json()
    assert overview["enabled"] is False
    assert {a["id"]: a["status"] for a in overview["actions"]}[action["id"]] == "cancelled"
    assert await claim(fleet, "web-1") == []


async def test_an_offline_server_gets_no_queued_actions(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    from sqlalchemy import update

    from app.models.enums import ServerStatus
    from app.models.server import Server

    _, server_id = await ready_server(api)
    await db_session.execute(
        update(Server).where(Server.id == server_id).values(status=ServerStatus.OFFLINE)
    )
    await db_session.commit()
    response = await api.post(f"/api/v1/servers/{server_id}/recovery/actions", json=restart())
    assert response.status_code == 409 and "offline" in response.json()["error"]["message"]
