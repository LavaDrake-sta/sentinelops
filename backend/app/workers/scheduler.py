"""In-process background jobs.

Each run takes a PostgreSQL advisory lock first: if several API replicas run, only one
of them executes a given job at a time, with no extra infrastructure (Redis, cron).
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.alerts.defaults import ensure_default_rules
from app.alerts.engine import EngineReport, evaluate_all
from app.alerts.notify import send_webhook
from app.core.config import Settings
from app.realtime.hub import Hub
from app.services.monitoring import mark_offline_servers, purge_old_data
from app.services.recovery import expire_actions

logger = logging.getLogger(__name__)

HEARTBEAT_LOCK_ID = 7_210_001
RETENTION_LOCK_ID = 7_210_002
ALERTS_LOCK_ID = 7_210_003
RECOVERY_LOCK_ID = 7_210_004

Job = Callable[[AsyncSession], Awaitable[object]]


async def run_locked(
    sessionmaker: async_sessionmaker[AsyncSession], lock_id: int, job: Job
) -> bool:
    """Run `job` only if no other process holds `lock_id`.

    The advisory lock belongs to one *connection*, so it is taken on a connection held
    for the whole run. The job gets its own session: it may commit freely, which hands
    its connection back to the pool. (Taking the lock through the job's session broke
    exactly there - the unlock could run on another pooled connection and the lock
    stayed held forever, silently stopping the job.)
    """
    engine: AsyncEngine = sessionmaker.kw["bind"]
    async with engine.connect() as lock_conn:
        got_lock = await lock_conn.scalar(text("SELECT pg_try_advisory_lock(:id)"), {"id": lock_id})
        await lock_conn.commit()
        if not got_lock:
            return False
        try:
            async with sessionmaker() as session:
                await job(session)
        finally:
            await lock_conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": lock_id})
            await lock_conn.commit()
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

        async def alerts() -> None:
            reports: list[EngineReport] = []

            async def job(session: AsyncSession) -> None:
                await ensure_default_rules(session)
                reports.append(await evaluate_all(session))

            await run_locked(self._sessionmaker, ALERTS_LOCK_ID, job)
            for report in reports:
                if report.opened or report.resolved:
                    await self._hub.publish({"type": "alerts.changed"})
                if report.status_changed:
                    await self._hub.publish({"type": "fleet.changed"})
                if s.alert_webhook_url:
                    await send_webhook(s.alert_webhook_url, report)

        async def recovery() -> None:
            servers: list[uuid.UUID] = []

            async def job(session: AsyncSession) -> None:
                servers.extend(
                    await expire_actions(
                        session,
                        result_deadline=timedelta(seconds=s.recovery_result_deadline_seconds),
                    )
                )

            await run_locked(self._sessionmaker, RECOVERY_LOCK_ID, job)
            for server_id in servers:
                await self._hub.publish({"type": "server.recovery", "server_id": str(server_id)})

        self._tasks = [
            asyncio.create_task(_every(s.heartbeat_check_interval_seconds, "heartbeat", heartbeat)),
            asyncio.create_task(_every(s.alert_evaluation_interval_seconds, "alerts", alerts)),
            asyncio.create_task(_every(s.retention_interval_seconds, "retention", retention)),
            asyncio.create_task(_every(s.recovery_expiry_interval_seconds, "recovery", recovery)),
        ]
        logger.info("scheduler_started")

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
