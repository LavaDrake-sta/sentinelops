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
from app.db.session import get_session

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


@pytest.fixture
async def api(app: FastAPI, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def _session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _session_override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
