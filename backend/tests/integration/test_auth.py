"""Sign-in, sessions, roles, CSRF, user management and the audit trail."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.enums import UserRole
from app.services.users import ensure_bootstrap_admin
from tests.integration.conftest import CSRF, TEST_PASSWORD, make_user

pytestmark = pytest.mark.integration


async def login(client: AsyncClient, email: str, password: str = TEST_PASSWORD):  # type: ignore[no-untyped-def]
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def test_sign_in_sets_a_hardened_cookie_and_sign_out_ends_the_session(
    anon: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user(db_session, "Adi@Example.com", UserRole.OPERATOR)

    response = await login(anon, "adi@example.com")  # email is case-insensitive

    assert response.status_code == 200 and response.json()["role"] == "operator"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    assert (await anon.get("/api/v1/auth/me")).json()["email"] == "Adi@Example.com"

    assert (await anon.post("/api/v1/auth/logout", headers=CSRF)).status_code == 204
    assert (await anon.get("/api/v1/auth/me")).status_code == 401


async def test_wrong_password_and_unknown_email_look_the_same(
    anon: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user(db_session, "adi@example.com", UserRole.VIEWER)

    wrong = await login(anon, "adi@example.com", "not the password")
    unknown = await login(anon, "nobody@example.com", "not the password")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


async def test_an_account_is_rate_limited_after_five_failures_even_with_the_right_password(
    anon: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user(db_session, "adi@example.com", UserRole.VIEWER)
    for _ in range(5):
        assert (await login(anon, "adi@example.com", "guess")).status_code == 401

    blocked = await login(anon, "adi@example.com")

    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0


async def test_everything_under_v1_needs_a_session(anon: AsyncClient) -> None:
    for path in ("/api/v1/servers", "/api/v1/alerts", "/api/v1/fleet/summary", "/api/v1/incidents"):
        response = await anon.get(path)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "sign_in_required"
    assert (await anon.get("/api/health")).status_code == 200  # probes stay public


async def test_changes_without_the_csrf_header_are_refused(api: AsyncClient) -> None:
    response = await api.post(
        "/api/v1/server-groups", json={"name": "x"}, headers={"X-Requested-With": ""}
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("role", "read", "acknowledge", "create_server"),
    [
        ("viewer", 200, 403, 403),
        ("operator", 200, 404, 403),  # 404: allowed, the alert just does not exist
        ("admin", 200, 404, 201),
    ],
)
async def test_roles(as_role, role: str, read: int, acknowledge: int, create_server: int) -> None:  # type: ignore[no-untyped-def]
    client = await as_role(role)

    assert (await client.get("/api/v1/servers")).status_code == read
    assert (
        await client.post(f"/api/v1/alerts/{uuid.uuid4()}/acknowledge")
    ).status_code == acknowledge
    assert (
        await client.post("/api/v1/servers", json={"name": f"s-{role}"})
    ).status_code == create_server


async def test_admin_manages_users_and_access_changes_apply_immediately(
    api: AsyncClient, anon: AsyncClient
) -> None:
    weak = await api.post(
        "/api/v1/users",
        json={"email": "eve@example.com", "display_name": "Eve", "password": "short"},
    )
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "weak_password"

    created = await api.post(
        "/api/v1/users",
        json={
            "email": "eve@example.com",
            "display_name": "Eve",
            "role": "operator",
            "password": TEST_PASSWORD,
        },
    )
    assert created.status_code == 201
    duplicate = await api.post(
        "/api/v1/users",
        json={"email": "EVE@example.com", "display_name": "Eve", "password": TEST_PASSWORD},
    )
    assert duplicate.status_code == 409

    assert (await login(anon, "eve@example.com")).status_code == 200
    assert (await anon.get("/api/v1/auth/me")).status_code == 200
    await api.patch(f"/api/v1/users/{created.json()['id']}", json={"is_active": False})
    assert (await anon.get("/api/v1/auth/me")).status_code == 401  # signed out at once
    assert (await login(anon, "eve@example.com")).status_code == 401


async def test_the_last_admin_cannot_lock_everyone_out(api: AsyncClient) -> None:
    me = (await api.get("/api/v1/auth/me")).json()

    demote = await api.patch(f"/api/v1/users/{me['id']}", json={"role": "viewer"})
    disable = await api.patch(f"/api/v1/users/{me['id']}", json={"is_active": False})

    assert demote.status_code == disable.status_code == 409


async def test_changing_your_password_signs_out_your_other_sessions(
    api: AsyncClient, anon: AsyncClient
) -> None:
    assert (await login(anon, "admin@example.com")).status_code == 200  # a second browser
    new = "an even longer passphrase 2026"

    changed = await api.post(
        "/api/v1/auth/password", json={"current_password": TEST_PASSWORD, "new_password": new}
    )

    assert changed.status_code == 204
    assert (await api.get("/api/v1/auth/me")).status_code == 200  # this one stays
    assert (await anon.get("/api/v1/auth/me")).status_code == 401  # the other is gone
    assert (await login(anon, "admin@example.com", new)).status_code == 200


async def test_audit_trail_records_who_did_what(api: AsyncClient, as_role) -> None:  # type: ignore[no-untyped-def]
    await api.post("/api/v1/server-groups", json={"name": "shop"})
    await api.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "nope"})

    trail = (await api.get("/api/v1/audit")).json()["items"]
    viewer = await as_role("viewer")

    actions = [(e["action"], e["actor_label"], e["success"]) for e in trail]
    assert ("group.create", "admin@example.com", True) in actions
    assert ("auth.login", "admin@example.com", False) in actions
    assert (await viewer.get("/api/v1/audit")).status_code == 403


async def test_service_level_audit_rows_name_the_target_and_the_caller(api: AsyncClient) -> None:
    server = (await api.post("/api/v1/servers", json={"name": "web-9"})).json()
    await api.post(f"/api/v1/servers/{server['id']}/agent-token")

    trail = (await api.get("/api/v1/audit")).json()["items"]
    issued = next(e for e in trail if e["action"] == "agent.token_issued")

    assert issued["details"]["name"] == "web-9"
    assert issued["ip"] == "127.0.0.1"  # written in service code, with no Request in hand


async def test_bootstrap_admin_is_created_once(
    db_session: AsyncSession, settings: Settings
) -> None:
    assert await ensure_bootstrap_admin(db_session, "first@example.com", TEST_PASSWORD) is True
    assert await ensure_bootstrap_admin(db_session, "second@example.com", TEST_PASSWORD) is False
