"""Queries behind the dashboard."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, literal_column, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.alerts import Alert
from app.models.enums import AlertStatus, LogLevel, LogSource
from app.models.logs import LogEntry
from app.models.metrics import (
    CpuMetric,
    DiskMetric,
    MemoryMetric,
    MetricSnapshot,
    NetworkMetric,
    ProcessMetric,
    ServiceStatusMetric,
)
from app.models.server import Server, ServerGroup
from app.schemas.agent_api import CpuIn, DiskIn, MemoryIn, NetworkIn, ProcessIn, ServiceIn
from app.schemas.telemetry import (
    FleetSummary,
    GroupHealth,
    LatestState,
    LogEntryRead,
    LogPage,
    Point,
    Series,
    SeriesMetric,
    ServerVitals,
    StatusCounts,
    TimeRange,
    TimeSeries,
)

# Range -> (window, bucket). Roughly 60-170 points per chart whatever the range.
RANGES: dict[str, tuple[timedelta, timedelta]] = {
    "1h": (timedelta(hours=1), timedelta(minutes=1)),
    "6h": (timedelta(hours=6), timedelta(minutes=5)),
    "24h": (timedelta(hours=24), timedelta(minutes=15)),
    "7d": (timedelta(days=7), timedelta(hours=1)),
}
LEVEL_ORDER = [LogLevel.WARNING, LogLevel.ERROR, LogLevel.CRITICAL]
_BUCKET_ORIGIN: Any = literal_column("TIMESTAMPTZ '2000-01-01 00:00:00+00'")


async def _require_server(session: AsyncSession, server_id: uuid.UUID) -> None:
    if await session.get(Server, server_id) is None:
        raise NotFoundError("Server not found")


# ---------------------------------------------------------------- latest state


async def latest_state(session: AsyncSession, server_id: uuid.UUID) -> LatestState:
    await _require_server(session, server_id)
    snap = await session.scalar(
        select(MetricSnapshot)
        .where(MetricSnapshot.server_id == server_id)
        .order_by(MetricSnapshot.collected_at.desc())
        .limit(1)
    )
    if snap is None:
        return LatestState()

    async def rows(model: Any) -> list[Any]:
        result = await session.scalars(select(model).where(model.snapshot_id == snap.id))
        return list(result.all())

    cpu = await session.get(CpuMetric, snap.id)
    memory = await session.get(MemoryMetric, snap.id)
    return LatestState(
        collected_at=snap.collected_at,
        uptime_seconds=snap.uptime_seconds,
        cpu=CpuIn.model_validate(cpu, from_attributes=True) if cpu else None,
        memory=MemoryIn.model_validate(memory, from_attributes=True) if memory else None,
        disks=[DiskIn.model_validate(r, from_attributes=True) for r in await rows(DiskMetric)],
        network=[
            NetworkIn.model_validate(r, from_attributes=True) for r in await rows(NetworkMetric)
        ],
        processes=[
            ProcessIn.model_validate(r, from_attributes=True) for r in await rows(ProcessMetric)
        ],
        services=[
            ServiceIn.model_validate(r, from_attributes=True)
            for r in await rows(ServiceStatusMetric)
        ],
        collector_errors=snap.collector_errors,
    )


# ---------------------------------------------------------------- time series


def _bucket(column: Any, size: timedelta) -> Any:
    # date_bin (PostgreSQL 14+) floors a timestamp to fixed-size buckets.
    return func.date_bin(
        text(f"INTERVAL '{int(size.total_seconds())} seconds'"), column, _BUCKET_ORIGIN
    )


async def time_series(
    session: AsyncSession,
    server_id: uuid.UUID,
    metric: SeriesMetric,
    time_range: TimeRange,
    now: datetime | None = None,
) -> TimeSeries:
    await _require_server(session, server_id)
    window, size = RANGES[time_range]
    since = (now or datetime.now(UTC)) - window
    series: dict[str, list[Point]] = {}

    def add(name: str, t: datetime, v: float | None) -> None:
        if v is not None:
            series.setdefault(name, []).append(Point(t=t, v=round(float(v), 2)))

    stmt: Select[Any]
    if metric in ("cpu", "memory"):
        model: Any = CpuMetric if metric == "cpu" else MemoryMetric
        bucket = _bucket(model.collected_at, size).label("t")
        stmt = (
            select(bucket, func.avg(model.percent))
            .where(model.server_id == server_id, model.collected_at >= since)
            .group_by(bucket)
            .order_by(bucket)
        )
        for t, v in (await session.execute(stmt)).all():
            add(metric, t, v)
    elif metric == "disk":
        bucket = _bucket(DiskMetric.collected_at, size).label("t")
        stmt = (
            select(DiskMetric.mountpoint, bucket, func.avg(DiskMetric.percent))
            .where(DiskMetric.server_id == server_id, DiskMetric.collected_at >= since)
            .group_by(DiskMetric.mountpoint, bucket)
            .order_by(DiskMetric.mountpoint, bucket)
        )
        for mountpoint, t, v in (await session.execute(stmt)).all():
            add(mountpoint, t, v)
    else:
        # Total across interfaces per snapshot, then averaged per bucket.
        per_snapshot = (
            select(
                NetworkMetric.collected_at.label("collected_at"),
                func.sum(NetworkMetric.bytes_sent_per_sec).label("sent"),
                func.sum(NetworkMetric.bytes_recv_per_sec).label("recv"),
            )
            .where(NetworkMetric.server_id == server_id, NetworkMetric.collected_at >= since)
            .group_by(NetworkMetric.snapshot_id, NetworkMetric.collected_at)
            .subquery()
        )
        bucket = _bucket(per_snapshot.c.collected_at, size).label("t")
        stmt = (
            select(bucket, func.avg(per_snapshot.c.sent), func.avg(per_snapshot.c.recv))
            .group_by(bucket)
            .order_by(bucket)
        )
        for t, sent, recv in (await session.execute(stmt)).all():
            add("sent", t, sent)
            add("received", t, recv)

    return TimeSeries(
        metric=metric,
        range=time_range,
        bucket_seconds=int(size.total_seconds()),
        unit="bytes_per_second" if metric == "network" else "percent",
        series=[Series(name=name, points=points) for name, points in series.items()],
    )


# ---------------------------------------------------------------- logs


async def server_logs(
    session: AsyncSession,
    server_id: uuid.UUID,
    *,
    min_level: LogLevel | None,
    source: LogSource | None,
    search: str | None,
    before_id: int | None,
    limit: int,
) -> LogPage:
    """Newest first, keyset-paginated: `before_id` instead of OFFSET, so page N costs the
    same as page 1 and new lines arriving meanwhile do not shift the pages."""
    await _require_server(session, server_id)
    conditions = [LogEntry.server_id == server_id]
    if min_level is not None:
        conditions.append(LogEntry.level.in_(LEVEL_ORDER[LEVEL_ORDER.index(min_level) :]))
    if source is not None:
        conditions.append(LogEntry.source == source)
    if search:
        conditions.append(
            func.to_tsvector(literal_column("'simple'"), LogEntry.message).op("@@")(
                func.websearch_to_tsquery(literal_column("'simple'"), search)
            )
        )
    if before_id is not None:
        conditions.append(LogEntry.id < before_id)
    result = await session.scalars(
        select(LogEntry).where(and_(*conditions)).order_by(LogEntry.id.desc()).limit(limit + 1)
    )
    rows = list(result.all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    return LogPage(
        items=[LogEntryRead.model_validate(r) for r in rows],
        next_before_id=rows[-1].id if has_more and rows else None,
    )


# ---------------------------------------------------------------- fleet


def _counts(rows: list[tuple[str, int]]) -> StatusCounts:
    counts = StatusCounts()
    for status, n in rows:
        setattr(counts, status, n)
        counts.total += n
    return counts


async def fleet_summary(session: AsyncSession) -> FleetSummary:
    overall = await session.execute(select(Server.status, func.count()).group_by(Server.status))
    active_alerts = await session.scalar(
        select(func.count()).select_from(Alert).where(Alert.status != AlertStatus.RESOLVED)
    )
    per_group = await session.execute(
        select(ServerGroup.id, Server.status, func.count(Server.id))
        .join(Server, Server.group_id == ServerGroup.id, isouter=True)
        .group_by(ServerGroup.id, Server.status)
    )
    by_group: dict[uuid.UUID, list[tuple[str, int]]] = {}
    for group_id, status, n in per_group.all():
        if status is not None:
            by_group.setdefault(group_id, []).append((status, n))

    groups = []
    for group in (await session.scalars(select(ServerGroup).order_by(ServerGroup.name))).all():
        counts = _counts(by_group.get(group.id, []))
        degraded = (
            group.min_healthy_servers is not None and counts.healthy < group.min_healthy_servers
        )
        groups.append(
            GroupHealth(
                id=group.id,
                name=group.name,
                min_healthy_servers=group.min_healthy_servers,
                servers=counts,
                degraded=degraded,
            )
        )
    return FleetSummary(
        servers=_counts([(s, n) for s, n in overall.all()]),
        active_alerts=int(active_alerts or 0),
        groups=groups,
    )


async def fleet_vitals(session: AsyncSession) -> list[ServerVitals]:
    """Latest CPU / memory / fullest disk of every server in one query.

    DISTINCT ON (server_id) ... ORDER BY server_id, collected_at DESC picks each server's
    newest snapshot, served by the (server_id, collected_at) unique index.
    """
    latest = (
        select(MetricSnapshot.id, MetricSnapshot.server_id, MetricSnapshot.collected_at)
        .distinct(MetricSnapshot.server_id)
        .order_by(MetricSnapshot.server_id, MetricSnapshot.collected_at.desc())
        .subquery()
    )
    disk_max = (
        select(DiskMetric.snapshot_id, func.max(DiskMetric.percent).label("pct"))
        .group_by(DiskMetric.snapshot_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            latest.c.server_id,
            latest.c.collected_at,
            CpuMetric.percent,
            MemoryMetric.percent,
            disk_max.c.pct,
        )
        .select_from(latest)
        .outerjoin(CpuMetric, CpuMetric.snapshot_id == latest.c.id)
        .outerjoin(MemoryMetric, MemoryMetric.snapshot_id == latest.c.id)
        .outerjoin(disk_max, disk_max.c.snapshot_id == latest.c.id)
    )
    return [
        ServerVitals(
            server_id=server_id,
            collected_at=collected_at,
            cpu_percent=cpu,
            memory_percent=mem,
            disk_max_percent=disk,
        )
        for server_id, collected_at, cpu, mem, disk in rows.all()
    ]
