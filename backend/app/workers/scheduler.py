"""In-process background jobs.

Each run takes a PostgreSQL advisory lock first: if several API replicas run, only one
of them executes a given job at a time, with no extra infrastructure (Redis, cron).
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.realtime.hub import Hub
from app.services.monitoring import mark_offline_servers, purge_old_data

logger = logging.getLogger(__name__)

HEARTBEAT_LOCK_ID = 7_210_001
RETENTION_LOCK_ID = 7_210_002

Job = Callable[[AsyncSession], Awaitable[object]]


async def run_locked(
    sessionmaker: async_sessionmaker[AsyncSession], lock_id: int, job: Job
) -> bool:
    async with sessionmaker() as session:
        got_lock = await session.scalar(text("SELECT pg_try_advisory_lock(:id)"), {"id": lock_id})
        if not got_lock:
            return False
        try:
            await job(session)
        finally:
            await session.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": lock_id})
            await session.commit()
    return True


async def _every(interval: float, name: str, run: Callable[[], Awaitable[object]]) -> None:
    while True:
        try:
            await run()
        except Exception:
            logger.exception("background_job_failed", extra={"job": name})
        await asyncio.sleep(interval)


class Scheduler:
    def __init__(
        self, settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], hub: Hub
    ) -> None:
        self._settings = settings
        self._sessionmaker = sessionmaker
        self._hub = hub
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        s = self._settings
        timeout = timedelta(seconds=s.heartbeat_timeout_seconds)

        async def heartbeat() -> None:
            changed: list[str] = []

            async def job(session: AsyncSession) -> None:
                changed.extend(await mark_offline_servers(session, silent_for=timeout))

            await run_locked(self._sessionmaker, HEARTBEAT_LOCK_ID, job)
            if changed:
                await self._hub.publish({"type": "fleet.changed"})

        async def retention() -> None:
            await run_locked(
                self._sessionmaker,
                RETENTION_LOCK_ID,
                lambda session: purge_old_data(
                    session, metrics_days=s.metrics_retention_days, logs_days=s.logs_retention_days
                ),
            )

        self._tasks = [
            asyncio.create_task(_every(s.heartbeat_check_interval_seconds, "heartbeat", heartbeat)),
            asyncio.create_task(_every(s.retention_interval_seconds, "retention", retention)),
        ]
        logger.info("scheduler_started")

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
