"""Liveness and readiness probes.

- /health (liveness): "is the process alive?" Never touches dependencies. If it
  checked the DB, a database blip would make Docker restart a healthy API.
- /ready (readiness): "can it serve traffic right now?" Checks the database with a
  timeout and returns 503 when it cannot, so a load balancer stops routing to it.
"""

import asyncio
import logging
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import __version__
from app.api.deps import get_app_settings
from app.core.config import Settings
from app.schemas.health import HealthResponse, ReadinessResponse

logger = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


class DatabaseProbe(Protocol):
    async def ping(self) -> None: ...


class SqlAlchemyProbe:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def ping(self) -> None:
        async with self._engine.connect() as conn:
            await conn.execute(text("SELECT 1"))


def get_database_probe(request: Request) -> DatabaseProbe:
    return SqlAlchemyProbe(request.app.state.engine)


@router.get("/health", response_model=HealthResponse)
async def health(settings: Annotated[Settings, Depends(get_app_settings)]) -> HealthResponse:
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "A dependency is unavailable"}},
)
async def ready(
    probe: Annotated[DatabaseProbe, Depends(get_database_probe)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ReadinessResponse | JSONResponse:
    try:
        await asyncio.wait_for(probe.ping(), timeout=settings.readiness_timeout_seconds)
    except Exception:  # a probe must report any failure, never crash
        logger.warning("readiness_check_failed", extra={"check": "database"}, exc_info=True)
        body = ReadinessResponse(status="not_ready", checks={"database": "error"})
        return JSONResponse(body.model_dump(), status_code=503)
    return ReadinessResponse(status="ready", checks={"database": "ok"})
