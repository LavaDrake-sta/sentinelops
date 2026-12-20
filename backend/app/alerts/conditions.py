"""Turn one alert rule into the list of (server, resource) pairs where it fires *now*.

Evaluation is stateless: every pass looks at the stored telemetry of the last
`duration_seconds`, so the engine survives restarts and needs no in-memory timers.
"CPU > 90% for 5 minutes" means every sample of the last 5 minutes was above 90%, and
the samples really cover those 5 minutes (a server that just came back with one hot
sample does not count).
"""

from __future__ import annotations

import fnmatch
import operator
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, case, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.anomaly import is_anomalous, robust_score
from app.models.alerts import AlertRule
from app.models.enums import (
    AlertMetric,
    Comparison,
    DetectionMethod,
    LogLevel,
    SecurityEventKind,
    ServerStatus,
)
from app.models.logs import LogEntry
from app.models.metrics import (
    CpuMetric,
    DiskMetric,
    MemoryMetric,
    ProcessMetric,
    ServiceStatusMetric,
)
from app.models.security import SecurityEvent
from app.models.server import Agent, Server

# A sample older than this is not "current" for duration-less rules.
FRESH_SECONDS = 120
# A duration rule looks back this much further than its duration, so that the oldest sample
# it sees is at least `duration` old whatever the agent's phase. Without it, a 30 s rule on
# an agent reporting every 15 s, evaluated every 30 s, saw two samples whose oldest could be
# stuck under 30 s on every cycle, and never fired (found on a real AWS deployment).
DURATION_SLACK = timedelta(seconds=30)
ERROR_RATE_DEFAULT_WINDOW = 300
ANOMALY_DEFAULT_WINDOW = 300
ANOMALY_BASELINE = timedelta(hours=24)
ANOMALY_MIN_BASELINE_MINUTES = 60
# Floors that keep anomaly detection quiet on flat, idle servers (percentage points).
ANOMALY_MIN_SPREAD = 2.0
ANOMALY_MIN_DELTA = 10.0

SERVICE_DOWN_STATES = ("failed", "inactive")

COMPARE: dict[Comparison, Callable[[float, float], bool]] = {
    Comparison.GT: operator.gt,
    Comparison.GTE: operator.ge,
    Comparison.LT: operator.lt,
    Comparison.LTE: operator.le,
}
SYMBOL = {Comparison.GT: ">", Comparison.GTE: "≥", Comparison.LT: "<", Comparison.LTE: "≤"}


@dataclass(frozen=True, slots=True)
class Firing:
    server_id: uuid.UUID
    resource_key: str
    value: float | None
    title: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Target:
    """A server a rule applies to."""

    id: uuid.UUID
    name: str
    status: ServerStatus


def _samples(metric: AlertMetric) -> Select[Any]:
    """(server_id, resource_key, collected_at, value) rows for a metric.

    For service/process rules the value is 1 when down, so "down for 5 minutes" is just
    "value >= 1 in every sample of 5 minutes".
    """
    if metric is AlertMetric.CPU_PERCENT:
        m = CpuMetric
        return select(m.server_id, literal("").label("res"), m.collected_at, m.percent.label("v"))
    if metric is AlertMetric.MEMORY_PERCENT:
        mm = MemoryMetric
        return select(
            mm.server_id, literal("").label("res"), mm.collected_at, mm.percent.label("v")
        )
    if metric is AlertMetric.DISK_PERCENT:
        d = DiskMetric
        return select(d.server_id, d.mountpoint.label("res"), d.collected_at, d.percent.label("v"))
    if metric is AlertMetric.PROCESS_DOWN:
        p = ProcessMetric
        down = case((p.running.is_(False), 1.0), else_=0.0)
        return select(p.server_id, p.name.label("res"), p.collected_at, down.label("v"))
    if metric is AlertMetric.SERVICE_DOWN:
        s = ServiceStatusMetric
        down = case((s.active_state.in_(SERVICE_DOWN_STATES), 1.0), else_=0.0)
        return select(s.server_id, s.name.label("res"), s.collected_at, down.label("v"))
    raise ValueError(f"no sample source for {metric}")


def _matches(resource: str, pattern: str | None) -> bool:
    return pattern is None or fnmatch.fnmatchcase(resource, pattern)


def _effective_comparison(rule: AlertRule) -> tuple[Comparison, float]:
    if rule.metric in (
        AlertMetric.SERVICE_DOWN,
        AlertMetric.PROCESS_DOWN,
        AlertMetric.NEW_LISTENING_PORT,
        AlertMetric.SENSITIVE_FILE_CHANGED,
    ):
        return Comparison.GTE, 1.0
    assert rule.comparison is not None and rule.threshold is not None  # noqa: S101 - DB CHECK
    return rule.comparison, rule.threshold


def _title(rule: AlertRule, target: Target, resource: str, value: float) -> str:
    where = f"{target.name}{f' {resource}' if resource else ''}"
    match rule.metric:
        case AlertMetric.SERVICE_DOWN:
            return f"{where}: service is down"
        case AlertMetric.PROCESS_DOWN:
            return f"{where}: process is not running"
        case AlertMetric.CPU_PERCENT:
            label = "CPU"
        case AlertMetric.MEMORY_PERCENT:
            label = "Memory"
        case AlertMetric.DISK_PERCENT:
            label = "Disk"
        case _:
            label = rule.metric.value
    comparison, threshold = _effective_comparison(rule)
    span = f" for {rule.duration_seconds // 60} min" if rule.duration_seconds >= 60 else ""
    return f"{where}: {label} {value:.0f}% ({SYMBOL[comparison]} {threshold:g}%{span})"


async def _threshold(
    session: AsyncSession, rule: AlertRule, targets: dict[uuid.UUID, Target], now: datetime
) -> list[Firing]:
    comparison, threshold = _effective_comparison(rule)
    samples = _samples(rule.metric).subquery()
    in_scope = samples.c.server_id.in_(list(targets))
    firing: list[Firing] = []

    if rule.duration_seconds == 0:
        # Latest sample per (server, resource), if it is recent.
        latest = (
            select(samples.c.server_id, samples.c.res, samples.c.v)
            .where(in_scope, samples.c.collected_at >= now - timedelta(seconds=FRESH_SECONDS))
            .distinct(samples.c.server_id, samples.c.res)
            .order_by(samples.c.server_id, samples.c.res, samples.c.collected_at.desc())
        )
        for server_id, res, value in (await session.execute(latest)).all():
            if _matches(res, rule.resource_filter) and COMPARE[comparison](value, threshold):
                target = targets[server_id]
                firing.append(Firing(server_id, res, value, _title(rule, target, res, value)))
        return firing

    duration = timedelta(seconds=rule.duration_seconds)
    window_start = now - duration - DURATION_SLACK
    agg = (
        select(
            samples.c.server_id,
            samples.c.res,
            func.count().label("n"),
            func.min(samples.c.collected_at).label("first"),
            func.max(samples.c.collected_at).label("last"),
            func.min(samples.c.v).label("lo"),
            func.max(samples.c.v).label("hi"),
            func.avg(samples.c.v).label("avg"),
        )
        .where(in_scope, samples.c.collected_at >= window_start)
        .group_by(samples.c.server_id, samples.c.res)
    )
    for row in (await session.execute(agg)).all():
        if not _matches(row.res, rule.resource_filter):
            continue
        # The condition must have been observed for the whole duration: every sample since
        # window_start breaches (checked below), and the oldest of them is old enough.
        covered = now - row.first >= duration
        fresh = row.last >= now - timedelta(seconds=FRESH_SECONDS)
        if row.n < 2 or not covered or not fresh:
            continue
        # Every sample must satisfy the condition: the extreme on the "safe" side does.
        extreme = row.lo if comparison in (Comparison.GT, Comparison.GTE) else row.hi
        if COMPARE[comparison](extreme, threshold):
            target = targets[row.server_id]
            value = float(row.avg)
            firing.append(
                Firing(
                    row.server_id,
                    row.res,
                    value,
                    _title(rule, target, row.res, value),
                    {"samples": row.n, "min": row.lo, "max": row.hi},
                )
            )
    return firing


async def _heartbeat(
    session: AsyncSession, targets: dict[uuid.UUID, Target], now: datetime
) -> list[Firing]:
    offline = [t for t in targets.values() if t.status is ServerStatus.OFFLINE]
    if not offline:
        return []
    last_seen: dict[uuid.UUID, datetime | None] = {
        server_id: seen
        for server_id, seen in (
            await session.execute(
                select(Agent.server_id, func.max(Agent.last_seen_at))
                .where(Agent.server_id.in_([t.id for t in offline]))
                .group_by(Agent.server_id)
            )
        ).all()
    }
    firing = []
    for target in offline:
        seen = last_seen.get(target.id)
        silent = (now - seen).total_seconds() if seen else None
        firing.append(
            Firing(
                target.id,
                "",
                silent,
                f"{target.name}: agent stopped reporting",
                {"last_seen_at": seen.isoformat() if seen else None},
            )
        )
    return firing


async def _error_log_rate(
    session: AsyncSession, rule: AlertRule, targets: dict[uuid.UUID, Target], now: datetime
) -> list[Firing]:
    comparison, threshold = _effective_comparison(rule)
    window = rule.duration_seconds or ERROR_RATE_DEFAULT_WINDOW
    counts: dict[uuid.UUID, int] = {
        server_id: n
        for server_id, n in (
            await session.execute(
                select(LogEntry.server_id, func.count())
                .where(
                    LogEntry.server_id.in_(list(targets)),
                    LogEntry.level.in_((LogLevel.ERROR, LogLevel.CRITICAL)),
                    LogEntry.logged_at >= now - timedelta(seconds=window),
                )
                .group_by(LogEntry.server_id)
            )
        ).all()
    }
    firing = []
    for server_id, n in counts.items():
        if COMPARE[comparison](float(n), threshold):
            name = targets[server_id].name
            firing.append(
                Firing(
                    server_id,
                    "",
                    float(n),
                    f"{name}: {n} errors in the last {window // 60} min",
                    {"window_seconds": window},
                )
            )
    return firing


async def _anomaly(
    session: AsyncSession, rule: AlertRule, targets: dict[uuid.UUID, Target], now: datetime
) -> list[Firing]:
    if rule.metric not in (AlertMetric.CPU_PERCENT, AlertMetric.MEMORY_PERCENT):
        return []
    assert rule.sensitivity is not None  # noqa: S101 - DB CHECK
    window = rule.duration_seconds or ANOMALY_DEFAULT_WINDOW
    recent_start = now - timedelta(seconds=window)
    samples = _samples(rule.metric).subquery()
    in_scope = samples.c.server_id.in_(list(targets))

    recent: dict[uuid.UUID, float] = {
        server_id: float(avg)
        for server_id, avg in (
            await session.execute(
                select(samples.c.server_id, func.avg(samples.c.v))
                .where(in_scope, samples.c.collected_at >= recent_start)
                .group_by(samples.c.server_id)
                .having(func.count() >= 2)
            )
        ).all()
    }
    if not recent:
        return []
    # Baseline: one-minute averages over the previous 24 hours (less noise, fewer rows).
    minute = func.date_bin(timedelta(minutes=1), samples.c.collected_at, literal(now))
    baseline_rows = (
        await session.execute(
            select(samples.c.server_id, func.avg(samples.c.v))
            .where(
                samples.c.server_id.in_(list(recent)),
                samples.c.collected_at >= now - ANOMALY_BASELINE,
                samples.c.collected_at < recent_start,
            )
            .group_by(samples.c.server_id, minute)
        )
    ).all()
    baselines: dict[uuid.UUID, list[float]] = {}
    for server_id, value in baseline_rows:
        baselines.setdefault(server_id, []).append(float(value))

    above = rule.comparison in (None, Comparison.GT, Comparison.GTE)
    label = "CPU" if rule.metric is AlertMetric.CPU_PERCENT else "Memory"
    firing = []
    for server_id, current in recent.items():
        baseline = baselines.get(server_id, [])
        if len(baseline) < ANOMALY_MIN_BASELINE_MINUTES:
            continue  # not enough history to know what "normal" is
        result = robust_score(float(current), baseline, min_spread=ANOMALY_MIN_SPREAD)
        if result and is_anomalous(
            result, sensitivity=rule.sensitivity, min_delta=ANOMALY_MIN_DELTA, above=above
        ):
            name = targets[server_id].name
            direction = "above" if above else "below"
            firing.append(
                Firing(
                    server_id,
                    "",
                    result.current,
                    f"{name}: {label} {result.current:.0f}%, unusually {direction} its normal "
                    f"{result.median:.0f}%",
                    {
                        "baseline_median": round(result.median, 2),
                        "baseline_spread": round(result.spread, 2),
                        "score": round(result.score, 2),
                        "baseline_minutes": len(baseline),
                    },
                )
            )
    return firing


SECURITY_WINDOWS = {
    AlertMetric.FAILED_LOGINS: 300,
    AlertMetric.NEW_LISTENING_PORT: 3600,
    AlertMetric.SENSITIVE_FILE_CHANGED: 3600,
}
FILE_VERBS = {
    SecurityEventKind.FILE_CHANGED: "changed",
    SecurityEventKind.FILE_CREATED: "was created",
    SecurityEventKind.FILE_REMOVED: "was removed",
}


async def _security(
    session: AsyncSession, rule: AlertRule, targets: dict[uuid.UUID, Target], now: datetime
) -> list[Firing]:
    """Security rules look at events in a window: the alert stays open while the event is
    recent, then resolves - the pinned incident is what waits for a person."""
    window = rule.duration_seconds or SECURITY_WINDOWS[rule.metric]
    since = now - timedelta(seconds=window)
    in_scope = SecurityEvent.server_id.in_(list(targets))
    span = f"{window // 60} min" if window < 3600 else f"{window // 3600} h"
    firing: list[Firing] = []

    if rule.metric is AlertMetric.FAILED_LOGINS:
        comparison, threshold = _effective_comparison(rule)
        rows = await session.execute(
            select(
                SecurityEvent.server_id,
                func.host(SecurityEvent.source_ip),
                func.count(),
                func.array_agg(func.distinct(SecurityEvent.user_name)),
            )
            .where(
                in_scope,
                SecurityEvent.kind.in_(
                    (SecurityEventKind.LOGIN_FAILED, SecurityEventKind.INVALID_USER)
                ),
                SecurityEvent.source_ip.is_not(None),
                SecurityEvent.occurred_at >= since,
            )
            .group_by(SecurityEvent.server_id, SecurityEvent.source_ip)
        )
        for server_id, ip, n, users in rows.all():
            if not _matches(ip, rule.resource_filter) or not COMPARE[comparison](
                float(n), threshold
            ):
                continue
            tried = sorted(u for u in users if u)[:10]
            firing.append(
                Firing(
                    server_id,
                    ip,
                    float(n),
                    f"{targets[server_id].name}: {n} failed logins from {ip} in {span}",
                    {"source_ip": ip, "users_tried": tried, "window_seconds": window},
                )
            )
        return firing

    kinds = (
        (SecurityEventKind.PORT_OPENED,)
        if rule.metric is AlertMetric.NEW_LISTENING_PORT
        else tuple(FILE_VERBS)
    )
    latest = (
        select(SecurityEvent)
        .where(in_scope, SecurityEvent.kind.in_(kinds), SecurityEvent.occurred_at >= since)
        .distinct(SecurityEvent.server_id, SecurityEvent.resource)
        .order_by(SecurityEvent.server_id, SecurityEvent.resource, SecurityEvent.occurred_at.desc())
    )
    for event in (await session.scalars(latest)).all():
        resource = event.resource or ""
        if not _matches(resource, rule.resource_filter):
            continue
        name = targets[event.server_id].name
        if rule.metric is AlertMetric.NEW_LISTENING_PORT:
            process = event.detail.get("process")
            port = resource.split("/", 1)[-1]
            title = f"{name}: new listening port {port}" + (f" ({process})" if process else "")
        else:
            title = f"{name}: {resource} {FILE_VERBS[event.kind]}"
        firing.append(
            Firing(
                event.server_id,
                resource,
                None,
                title,
                {
                    "event": event.message,
                    "occurred_at": event.occurred_at.isoformat(),
                    **event.detail,
                },
            )
        )
    return firing


async def evaluate_rule(
    session: AsyncSession, rule: AlertRule, targets: dict[uuid.UUID, Target], now: datetime
) -> list[Firing]:
    """Where does `rule` fire right now, among `targets`?"""
    if not targets:
        return []
    if rule.metric is AlertMetric.HEARTBEAT:
        return await _heartbeat(session, targets, now)
    if rule.metric in SECURITY_WINDOWS:
        # Events, not samples: an offline server's recent events still count.
        return await _security(session, rule, targets, now)
    # Metric rules only look at servers that are reporting.
    reporting = {k: t for k, t in targets.items() if t.status is not ServerStatus.OFFLINE}
    if not reporting:
        return []
    if rule.detection is DetectionMethod.ANOMALY:
        return await _anomaly(session, rule, reporting, now)
    if rule.metric is AlertMetric.ERROR_LOG_RATE:
        return await _error_log_rate(session, rule, reporting, now)
    return await _threshold(session, rule, reporting, now)


async def load_targets(session: AsyncSession) -> dict[uuid.UUID, Target]:
    rows = await session.execute(select(Server.id, Server.name, Server.status, Server.group_id))
    return {r.id: Target(r.id, r.name, r.status) for r in rows.all()}


async def group_members(session: AsyncSession) -> dict[uuid.UUID, set[uuid.UUID]]:
    rows = await session.execute(
        select(Server.group_id, Server.id).where(Server.group_id.is_not(None))
    )
    members: dict[uuid.UUID, set[uuid.UUID]] = {}
    for group_id, server_id in rows.all():
        members.setdefault(group_id, set()).add(server_id)
    return members
