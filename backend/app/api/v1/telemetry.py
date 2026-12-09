"""Read endpoints behind the dashboard."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.enums import LogLevel, LogSource
from app.schemas.telemetry import (
    FleetSummary,
    LatestState,
    LogPage,
    SeriesMetric,
    ServerVitals,
    TimeRange,
    TimeSeries,
)
from app.services import telemetry

router = APIRouter(prefix="/v1", tags=["telemetry"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/fleet/summary", response_model=FleetSummary)
async def get_fleet_summary(session: Session) -> FleetSummary:
    return await telemetry.fleet_summary(session)


@router.get("/fleet/vitals", response_model=list[ServerVitals])
async def get_fleet_vitals(session: Session) -> list[ServerVitals]:
    return await telemetry.fleet_vitals(session)


@router.get("/servers/{server_id}/latest", response_model=LatestState)
async def get_latest(server_id: uuid.UUID, session: Session) -> LatestState:
    return await telemetry.latest_state(session, server_id)


@router.get("/servers/{server_id}/timeseries", response_model=TimeSeries)
async def get_timeseries(
    server_id: uuid.UUID,
    session: Session,
    metric: SeriesMetric,
    range_: Annotated[TimeRange, Query(alias="range")] = "1h",
) -> TimeSeries:
    return await telemetry.time_series(session, server_id, metric, range_)


@router.get("/servers/{server_id}/logs", response_model=LogPage)
async def get_logs(
    server_id: uuid.UUID,
    session: Session,
    level: Annotated[LogLevel | None, Query(description="minimum level")] = None,
    source: LogSource | None = None,
    q: Annotated[str | None, Query(max_length=200, description="full-text search")] = None,
    cursor: Annotated[
        str | None, Query(max_length=200, description="next_cursor of the previous page")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> LogPage:
    return await telemetry.server_logs(
        session,
        server_id,
        min_level=level,
        source=source,
        search=q,
        cursor=cursor,
        limit=limit,
    )
