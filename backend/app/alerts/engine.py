"""One evaluation pass: which alerts should be open now, and make the database match.

    rules + telemetry ──► wanted alerts ──► reconcile with active alerts
                                              ├─ new            → open (unless cooling down)
                                              ├─ still wanted   → leave as is
                                              └─ no longer true → resolve automatically

Dedup is structural: an alert's `dedup_key` names the rule, server and resource, and a
partial unique index allows only one unresolved alert per key. Server status follows
the worst active alert, so the fleet page shows warning/critical without extra logic.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.conditions import Target, evaluate_rule, group_members, load_targets
from app.alerts.incidents import complete_incident_logs, pin_incident
from app.models.alerts import Alert, AlertRule
from app.models.enums import AlertKind, AlertMetric, AlertStatus, ServerStatus, Severity
from app.models.server import Server, ServerGroup

logger = logging.getLogger(__name__)

GROUP_DEGRADED_PREFIX = "system:group_degraded:"
# Statuses the engine may move between; pending and offline belong to the heartbeat.
_ALERTABLE = (ServerStatus.HEALTHY, ServerStatus.WARNING, ServerStatus.CRITICAL)
# "Up" for group availability = still reporting. A critical alert (a full disk, a
# brute-force attempt) does not mean the server stopped serving; offline does.
_UP = (ServerStatus.HEALTHY, ServerStatus.WARNING, ServerStatus.CRITICAL)


@dataclass(frozen=True, slots=True)
class Wanted:
    kind: AlertKind
    rule: AlertRule | None
    server_id: uuid.UUID | None
    group_id: uuid.UUID | None
    resource_key: str
    severity: Severity
    title: str
    value: float | None
    details: dict[str, Any]
    cooldown_seconds: int


@dataclass(frozen=True, slots=True)
class AlertChange:
    id: uuid.UUID
    title: str
    severity: Severity
    server_id: uuid.UUID | None


@dataclass(slots=True)
class EngineReport:
    opened: list[AlertChange] = field(default_factory=list)
    resolved: list[AlertChange] = field(default_factory=list)
    status_changed: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.opened or self.resolved or self.status_changed)


def rule_dedup_key(rule_id: uuid.UUID, server_id: uuid.UUID, resource_key: str) -> str:
    return f"rule:{rule_id}:{server_id}:{resource_key}"


def _scope(
    rule: AlertRule,
    targets: dict[uuid.UUID, Target],
    members: dict[uuid.UUID, set[uuid.UUID]],
) -> dict[uuid.UUID, Target]:
    if rule.server_id is not None:
        return {rule.server_id: targets[rule.server_id]} if rule.server_id in targets else {}
    if rule.group_id is not None:
        ids = members.get(rule.group_id, set())
        return {k: t for k, t in targets.items() if k in ids}
    return targets


async def _wanted(
    session: AsyncSession, now: datetime
) -> tuple[dict[str, Wanted], dict[uuid.UUID, Target]]:
    targets = await load_targets(session)
    members = await group_members(session)
    wanted: dict[str, Wanted] = {}

    rules = (await session.scalars(select(AlertRule).where(AlertRule.enabled))).all()
    for rule in rules:
        try:
            # A savepoint per rule: one broken rule must not stop the others.
            async with session.begin_nested():
                firing = await evaluate_rule(session, rule, _scope(rule, targets, members), now)
        except Exception:
            logger.exception("alert_rule_failed", extra={"rule_id": str(rule.id)})
            continue
        for f in firing:
            wanted[rule_dedup_key(rule.id, f.server_id, f.resource_key)] = Wanted(
                kind=AlertKind.RULE,
                rule=rule,
                server_id=f.server_id,
                group_id=None,
                resource_key=f.resource_key,
                severity=rule.severity,
                title=f.title[:300],
                value=f.value,
                details={**f.details, "rule": rule.name},
                cooldown_seconds=rule.cooldown_seconds,
            )

    # Built-in group rule: an application needs at least N of its servers up.
    groups = (
        await session.scalars(
            select(ServerGroup).where(ServerGroup.min_healthy_servers.is_not(None))
        )
    ).all()
    for group in groups:
        ids = members.get(group.id, set())
        up = sum(1 for i in ids if targets[i].status in _UP)
        assert group.min_healthy_servers is not None  # noqa: S101 - filtered above
        if up < group.min_healthy_servers:
            wanted[f"{GROUP_DEGRADED_PREFIX}{group.id}"] = Wanted(
                kind=AlertKind.SYSTEM,
                rule=None,
                server_id=None,
                group_id=group.id,
                resource_key="",
                severity=Severity.CRITICAL,
                title=(
                    f"{group.name}: only {up} of {len(ids)} servers up "
                    f"(needs {group.min_healthy_servers})"
                ),
                value=float(up),
                details={"up": up, "servers": len(ids), "min_up": group.min_healthy_servers},
                cooldown_seconds=0,
            )
    return wanted, targets


def _keep_unwanted(
    alert: Alert, rules: dict[uuid.UUID, AlertRule], targets: dict[uuid.UUID, Target]
) -> bool:
    """An active alert that is no longer firing: keep it open anyway?"""
    if alert.kind is AlertKind.SYSTEM:
        # Group alerts clear themselves; other system alerts (a duplicated agent) need a
        # person to look at them.
        return not alert.dedup_key.startswith(GROUP_DEGRADED_PREFIX)
    rule = rules.get(alert.rule_id) if alert.rule_id else None
    if rule is None:
        return False  # rule disabled or deleted
    target = targets.get(alert.server_id) if alert.server_id else None
    # No data from an offline server is not evidence that its CPU recovered.
    return (
        target is not None
        and target.status is ServerStatus.OFFLINE
        and rule.metric is not AlertMetric.HEARTBEAT
    )


async def evaluate_all(session: AsyncSession, *, now: datetime | None = None) -> EngineReport:
    now = now or datetime.now(UTC)
    report = EngineReport()
    wanted, targets = await _wanted(session, now)
    rules = {w.rule.id: w.rule for w in wanted.values() if w.rule is not None}
    rules.update(
        {r.id: r for r in (await session.scalars(select(AlertRule).where(AlertRule.enabled))).all()}
    )

    active = (
        await session.scalars(select(Alert).where(Alert.status != AlertStatus.RESOLVED))
    ).all()
    active_keys = {a.dedup_key for a in active}

    for alert in active:
        if alert.dedup_key in wanted or _keep_unwanted(alert, rules, targets):
            continue
        alert.status = AlertStatus.RESOLVED
        alert.resolved_at = now
        report.resolved.append(AlertChange(alert.id, alert.title, alert.severity, alert.server_id))

    for key, w in wanted.items():
        if key in active_keys:
            continue
        if w.cooldown_seconds:
            recently = await session.scalar(
                select(Alert.id)
                .where(
                    Alert.dedup_key == key,
                    Alert.resolved_at >= now - timedelta(seconds=w.cooldown_seconds),
                )
                .limit(1)
            )
            if recently is not None:
                continue  # it just cleared: don't flap open/closed every pass
        alert_id = await session.scalar(
            pg_insert(Alert)
            .values(
                kind=w.kind,
                rule_id=w.rule.id if w.rule else None,
                server_id=w.server_id,
                group_id=w.group_id,
                resource_key=w.resource_key,
                dedup_key=key,
                severity=w.severity,
                title=w.title,
                details=w.details,
                trigger_value=w.value,
                opened_at=now,
            )
            .on_conflict_do_nothing()
            .returning(Alert.id)
        )
        if alert_id is not None:
            report.opened.append(AlertChange(alert_id, w.title, w.severity, w.server_id))
            if w.server_id is not None:
                await pin_incident(
                    session,
                    alert_id=alert_id,
                    server_id=w.server_id,
                    severity=w.severity,
                    title=w.title,
                    rule_name=w.rule.name if w.rule else None,
                    metric=w.rule.metric.value if w.rule else None,
                    trigger_value=w.value,
                    threshold=w.rule.threshold if w.rule else None,
                    at=now,
                )
    await complete_incident_logs(session, now)
    await session.flush()

    report.status_changed = await _sync_server_statuses(session)
    await session.commit()
    if report.opened or report.resolved:
        logger.info(
            "alerts_changed",
            extra={
                "opened": [a.title for a in report.opened],
                "resolved": [a.title for a in report.resolved],
            },
        )
    return report


async def _sync_server_statuses(session: AsyncSession) -> list[str]:
    """healthy / warning / critical = the worst active alert on the server."""
    worst: dict[uuid.UUID, ServerStatus] = {}
    rows = await session.execute(
        select(Alert.server_id, Alert.severity).where(
            Alert.status != AlertStatus.RESOLVED, Alert.server_id.is_not(None)
        )
    )
    for server_id, severity in rows.all():
        if severity is Severity.CRITICAL:
            worst[server_id] = ServerStatus.CRITICAL
        else:
            worst.setdefault(server_id, ServerStatus.WARNING)

    changed: list[str] = []
    servers = await session.execute(
        select(Server.id, Server.name, Server.status).where(Server.status.in_(_ALERTABLE))
    )
    for server_id, name, status in servers.all():
        target = worst.get(server_id, ServerStatus.HEALTHY)
        if target != status:
            await session.execute(
                update(Server)
                .where(Server.id == server_id, Server.status.in_(_ALERTABLE))
                .values(status=target)
            )
            changed.append(name)
    return changed
