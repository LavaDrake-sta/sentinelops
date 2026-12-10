"""The advisory lock that keeps background jobs single-run must always be released."""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.workers.scheduler import run_locked

pytestmark = pytest.mark.integration

LOCK_ID = 7_299_001


async def held_locks(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    async with sessionmaker() as session:
        count = await session.scalar(
            text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = :id"),
            {"id": LOCK_ID},
        )
    return int(count or 0)


async def test_lock_is_released_even_when_the_job_commits_and_the_pool_shuffles() -> None:
    # Regression: the lock used to be taken through the job's session. A commit inside the
    # job returned that connection to the pool, the unlock ran on another connection, and
    # the lock leaked - the heartbeat job then never ran again and no server went offline.
    engine = create_async_engine(os.environ["DATABASE_URL"], pool_size=5)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    keep_busy: list[AsyncSession] = []

    async def job(session: AsyncSession) -> None:
        await session.execute(text("SELECT 1"))
        await session.commit()  # hands the connection back to the pool
        other = sessionmaker()
        await other.execute(text("SELECT 1"))  # ...where another session picks it up
        keep_busy.append(other)

    try:
        assert await run_locked(sessionmaker, LOCK_ID, job) is True
        assert await held_locks(sessionmaker) == 0
        assert await run_locked(sessionmaker, LOCK_ID, job) is True  # can run again
    finally:
        for s in keep_busy:
            await s.close()
        await engine.dispose()


async def test_second_runner_is_skipped_while_the_first_holds_the_lock() -> None:
    engine = create_async_engine(os.environ["DATABASE_URL"])
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    inner: list[bool] = []

    async def outer_job(session: AsyncSession) -> None:
        async def noop(_: AsyncSession) -> None:
            return None

        inner.append(await run_locked(sessionmaker, LOCK_ID, noop))

    try:
        assert await run_locked(sessionmaker, LOCK_ID, outer_job) is True
        assert inner == [False]
    finally:
        await engine.dispose()
