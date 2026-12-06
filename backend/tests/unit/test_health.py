import asyncio

from fastapi import FastAPI
from httpx import AsyncClient

from app import __version__
from app.api.v1.health import get_database_probe


class OkProbe:
    async def ping(self) -> None:
        return None


class FailingProbe:
    async def ping(self) -> None:
        raise ConnectionRefusedError("db down")


class HangingProbe:
    async def ping(self) -> None:
        await asyncio.sleep(10)


async def test_health_is_ok_without_touching_the_database(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "test"}


async def test_ready_when_database_responds(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[get_database_probe] = OkProbe

    response = await client.get("/api/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}


async def test_not_ready_when_database_fails(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[get_database_probe] = FailingProbe

    response = await client.get("/api/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "error"}}


async def test_not_ready_when_database_hangs(app: FastAPI, client: AsyncClient) -> None:
    # settings fixture sets a 0.2s timeout; the probe must not block the request.
    app.dependency_overrides[get_database_probe] = HangingProbe

    response = await client.get("/api/ready")

    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "error"
