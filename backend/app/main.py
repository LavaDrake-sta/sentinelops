"""Application factory.

Run with:  uvicorn app.main:create_app --factory

A factory (instead of a module-level `app`) means importing the package has no side
effects, and every test can build an app with its own settings and engine.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.api.router import api_router
from app.api.v1.auth import LoginLimits
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.core.ratelimit import AgentLimits
from app.db.session import create_engine, create_sessionmaker
from app.realtime.hub import Hub
from app.services.users import ensure_bootstrap_admin
from app.workers.scheduler import Scheduler

logger = logging.getLogger("sentinelops")


async def _bootstrap_admin(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Create the first admin from configuration, once, on an installation without users."""
    assert settings.bootstrap_admin_email and settings.bootstrap_admin_password  # noqa: S101
    try:
        async with sessionmaker() as session:
            created = await ensure_bootstrap_admin(
                session,
                settings.bootstrap_admin_email,
                settings.bootstrap_admin_password.get_secret_value(),
            )
        if created:
            logger.info("bootstrap_admin_created", extra={"email": settings.bootstrap_admin_email})
    except Exception:
        # Never block startup (e.g. the database is still migrating): the CLI can do it.
        logger.exception("bootstrap_admin_failed")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    hub = Hub()
    scheduler = Scheduler(settings, sessionmaker, hub)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("startup", extra={"environment": settings.environment, "version": __version__})
        password = settings.bootstrap_admin_password
        if settings.bootstrap_admin_email and password and password.get_secret_value():
            await _bootstrap_admin(settings, sessionmaker)
        if settings.background_jobs_enabled:
            scheduler.start()
        yield
        await scheduler.stop()
        await hub.close_all()
        await engine.dispose()
        logger.info("shutdown")

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker
    app.state.hub = hub
    app.state.login_limits = LoginLimits()
    app.state.agent_limits = AgentLimits(
        agent_requests_per_minute=settings.agent_requests_per_minute,
        auth_failures=settings.auth_failures_per_ip,
        auth_failure_window_seconds=settings.auth_failure_window_seconds,
    )

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=[REQUEST_ID_HEADER],
        )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    # Added last => outermost: wraps CORS and the app, so every response gets an id.
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api")
    return app
