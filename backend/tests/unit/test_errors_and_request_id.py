import re

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import ConflictError


@pytest.fixture
def app_with_test_routes(app: FastAPI) -> FastAPI:
    async def conflict() -> None:
        raise ConflictError("Server name already registered", details={"name": "web-01"})

    async def crash() -> None:
        raise RuntimeError("secret connection string leaked")

    async def typed(n: int) -> dict[str, int]:
        return {"n": n}

    app.add_api_route("/api/_test/conflict", conflict)
    app.add_api_route("/api/_test/crash", crash)
    app.add_api_route("/api/_test/typed", typed)
    return app


@pytest.fixture
async def test_client(app_with_test_routes: FastAPI) -> AsyncClient:
    transport = ASGITransport(app=app_with_test_routes)
    return AsyncClient(transport=transport, base_url="http://test")


async def test_generates_request_id_when_missing(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_echoes_valid_incoming_request_id(client: AsyncClient) -> None:
    response = await client.get("/api/health", headers={"X-Request-ID": "trace-abc.123"})

    assert response.headers["X-Request-ID"] == "trace-abc.123"


async def test_replaces_unsafe_incoming_request_id(client: AsyncClient) -> None:
    response = await client.get("/api/health", headers={"X-Request-ID": "x" * 200})

    assert response.headers["X-Request-ID"] != "x" * 200
    assert len(response.headers["X-Request-ID"]) == 32


async def test_unknown_route_uses_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/does-not-exist")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["request_id"] == response.headers["X-Request-ID"]


async def test_app_error_maps_to_status_and_code(test_client: AsyncClient) -> None:
    async with test_client as c:
        response = await c.get("/api/_test/conflict")

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "conflict",
        "message": "Server name already registered",
        "request_id": response.headers["X-Request-ID"],
        "details": {"name": "web-01"},
    }


async def test_validation_error_envelope(test_client: AsyncClient) -> None:
    async with test_client as c:
        response = await c.get("/api/_test/typed", params={"n": "not-a-number"})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == ["query", "n"]


async def test_unhandled_exception_returns_safe_500(test_client: AsyncClient) -> None:
    async with test_client as c:
        response = await c.get("/api/_test/crash")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret" not in response.text
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
