"""Servers and groups API against a real PostgreSQL."""

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration


async def create_group(api: AsyncClient, name: str = "my-app", **extra: object) -> dict:
    response = await api.post("/api/v1/server-groups", json={"name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


async def create_server(api: AsyncClient, name: str, **extra: object) -> dict:
    response = await api.post("/api/v1/servers", json={"name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------- the multi-server scenario


async def test_three_servers_of_one_application_in_one_group(api: AsyncClient) -> None:
    group = await create_group(api, "my-app", min_healthy_servers=2)
    for name in ("web-1", "web-2", "web-3"):
        await create_server(api, name, group_id=group["id"], labels={"role": "web", "region": "il"})
    await create_server(api, "db-1", labels={"role": "database"})

    in_group = (await api.get("/api/v1/servers", params={"group_id": group["id"]})).json()
    group_after = (await api.get(f"/api/v1/server-groups/{group['id']}")).json()

    assert [s["name"] for s in in_group["items"]] == ["web-1", "web-2", "web-3"]
    assert in_group["total"] == 3
    assert all(s["group"]["name"] == "my-app" for s in in_group["items"])
    assert group_after["server_count"] == 3


async def test_new_server_defaults_pending_with_no_agent_and_recovery_off(
    api: AsyncClient,
) -> None:
    server = await create_server(api, "web-1")

    assert server["status"] == "pending"
    assert server["agent"] is None
    assert server["recovery_enabled"] is False
    assert server["environment"] == "production"
    assert server["labels"] == {}
    uuid.UUID(server["id"])


# ---------------------------------------------------------------- filters


async def test_filter_by_labels_environment_and_name(api: AsyncClient) -> None:
    await create_server(api, "web-1", labels={"role": "web"}, environment="production")
    await create_server(api, "web-staging", labels={"role": "web"}, environment="staging")
    await create_server(api, "db-1", labels={"role": "database"})

    by_label = await api.get("/api/v1/servers", params={"label": "role=web"})
    by_env = await api.get(
        "/api/v1/servers", params={"label": "role=web", "environment": "staging"}
    )
    by_name = await api.get("/api/v1/servers", params={"q": "db"})

    assert [s["name"] for s in by_label.json()["items"]] == ["web-1", "web-staging"]
    assert [s["name"] for s in by_env.json()["items"]] == ["web-staging"]
    assert [s["name"] for s in by_name.json()["items"]] == ["db-1"]


async def test_search_treats_wildcards_literally(api: AsyncClient) -> None:
    await create_server(api, "web-1")

    response = await api.get("/api/v1/servers", params={"q": "%"})

    assert response.json()["total"] == 0


async def test_pagination(api: AsyncClient) -> None:
    for i in range(5):
        await create_server(api, f"node-{i}")

    page = (await api.get("/api/v1/servers", params={"limit": 2, "offset": 2})).json()

    assert page["total"] == 5
    assert [s["name"] for s in page["items"]] == ["node-2", "node-3"]


async def test_malformed_label_filter_is_rejected(api: AsyncClient) -> None:
    response = await api.get("/api/v1/servers", params={"label": "role"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# ---------------------------------------------------------------- updates


async def test_patch_changes_only_sent_fields(api: AsyncClient) -> None:
    group = await create_group(api)
    server = await create_server(
        api, "web-1", description="first", labels={"role": "web"}, group_id=group["id"]
    )

    response = await api.patch(f"/api/v1/servers/{server['id']}", json={"environment": "staging"})

    body = response.json()
    assert response.status_code == 200
    assert body["environment"] == "staging"
    assert body["description"] == "first"
    assert body["labels"] == {"role": "web"}
    assert body["group"]["id"] == group["id"]


async def test_patch_null_group_removes_server_from_group(api: AsyncClient) -> None:
    group = await create_group(api)
    server = await create_server(api, "web-1", group_id=group["id"])

    response = await api.patch(f"/api/v1/servers/{server['id']}", json={"group_id": None})

    assert response.json()["group"] is None


# ---------------------------------------------------------------- deletes


async def test_deleting_a_group_keeps_its_servers(api: AsyncClient) -> None:
    group = await create_group(api)
    server = await create_server(api, "web-1", group_id=group["id"])

    assert (await api.delete(f"/api/v1/server-groups/{group['id']}")).status_code == 204

    remaining = (await api.get(f"/api/v1/servers/{server['id']}")).json()
    assert remaining["group"] is None


async def test_delete_server(api: AsyncClient) -> None:
    server = await create_server(api, "web-1")

    assert (await api.delete(f"/api/v1/servers/{server['id']}")).status_code == 204
    assert (await api.get(f"/api/v1/servers/{server['id']}")).status_code == 404


# ---------------------------------------------------------------- errors


async def test_duplicate_server_name_is_a_conflict(api: AsyncClient) -> None:
    await create_server(api, "web-1")

    response = await api.post("/api/v1/servers", json={"name": "web-1"})

    assert response.status_code == 409
    assert response.json()["error"]["message"] == "A server with this name already exists"


async def test_duplicate_group_name_is_a_conflict(api: AsyncClient) -> None:
    await create_group(api, "my-app")

    response = await api.post("/api/v1/server-groups", json={"name": "my-app"})

    assert response.status_code == 409


async def test_unknown_group_is_not_found(api: AsyncClient) -> None:
    response = await api.post(
        "/api/v1/servers", json={"name": "web-1", "group_id": str(uuid.uuid4())}
    )

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Server group not found"


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Web 1"},  # uppercase and space
        {"name": "-web"},  # must start alphanumeric
        {"name": "web-1", "labels": {"Role": "web"}},  # label keys are lowercase
        {"name": "web-1", "labels": {f"k{i}": "v" for i in range(21)}},  # too many labels
        {"name": "web-1", "environment": "prod"},  # unknown environment
        {"name": "web-1", "status": "healthy"},  # status is not client-settable
    ],
)
async def test_invalid_server_payloads_are_rejected(api: AsyncClient, payload: dict) -> None:
    response = await api.post("/api/v1/servers", json=payload)

    assert response.status_code == 422, response.text
