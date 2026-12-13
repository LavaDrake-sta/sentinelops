"""Integration test fixtures: a real PostgreSQL, migrated with Alembic.

Isolation: every test runs inside an outer transaction that is rolled back at the end.
The session joins it with SAVEPOINTs, so application code can call commit() normally
and the test still leaves nothing behind - fast, and no truncating between tests.
"""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from alembic import command
from app.auth.passwords import hash_password
from app.db.session import get_session
from app.models.enums import UserRole
from app.models.user import User

BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Bring the test database to the latest migration once per test run."""
    if os.environ.get("RUN_INTEGRATION_TESTS") != "1":
        yield
        return
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")
    _require_empty_database()
    yield


def _require_empty_database() -> None:
    """Tests run inside rolled-back transactions and assume a clean database. Stop early
    with a clear message instead of 37 confusing failures if it holds leftover data."""
    import asyncio

    async def count() -> int:
        engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
        async with engine.connect() as conn:
            total = await conn.scalar(
                text("SELECT (SELECT count(*) FROM servers) + (SELECT count(*) FROM server_groups)")
            )
        await engine.dispose()
        return int(total or 0)

    if asyncio.run(count()):
        pytest.exit(
            "The test database is not empty (leftover servers/groups). "
            "Use a dedicated, empty database for integration tests.",
            returncode=2,
        )


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
    connection = await engine.connect()
    transaction = await connection.begin()
    session = AsyncSession(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()
        await engine.dispose()


TEST_PASSWORD = "correct horse battery staple"
CSRF = {"X-Requested-With": "SentinelOps"}


async def make_user(db_session: AsyncSession, email: str, role: UserRole) -> None:
    db_session.add(
        User(
            email=email,
            display_name=email.split("@")[0],
            role=role,
            password_hash=hash_password(TEST_PASSWORD),
        )
    )
    await db_session.commit()


async def signed_in_client(app: FastAPI, email: str) -> AsyncClient:
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=CSRF)
    await client.__aenter__()
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture
async def anon(app: FastAPI, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Not signed in (agents, probes, the login page)."""

    async def _session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _session_override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.fixture
async def api(
    app: FastAPI, db_session: AsyncSession, anon: AsyncClient
) -> AsyncIterator[AsyncClient]:
    """Signed in as an admin: the default for tests that are not about permissions."""
    await make_user(db_session, "admin@example.com", UserRole.ADMIN)
    client = await signed_in_client(app, "admin@example.com")
    yield client
    await client.aclose()


@pytest.fixture
async def as_role(app: FastAPI, db_session: AsyncSession, anon: AsyncClient):  # type: ignore[no-untyped-def]
    """as_role("viewer") -> a client signed in as a fresh user with that role."""
    clients: list[AsyncClient] = []

    async def make(role: str) -> AsyncClient:
        email = f"{role}-{len(clients)}@example.com"
        await make_user(db_session, email, UserRole(role))
        client = await signed_in_client(app, email)
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()
