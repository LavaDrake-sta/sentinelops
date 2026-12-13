"""The Agents page: what each agent watches, how well it reports, and what it found.

Built for a fleet of hundreds: one row per server, computed with a handful of grouped
queries (not one per server), sorted so that what needs a person comes first. The
default view hides every agent that is fine.
"""

import fnmatch
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.alerts import Alert
from app.models.enums import AlertStatus, IncidentStatus, SecurityEventKind, ServerStatus, Severity
from app.models.incidents import Incident
from app.models.metrics import MetricSnapshot
from app.models.security import SecurityEvent
from app.models.server import Agent, Server, ServerGroup
from app.schemas.alerts import AlertRead
from app.schemas.fleet_agents import (
    AgentDetail,
    AgentPage,
    AgentRow,
    AgentSummary,
    Delivery,
    Issue,
    Reporting,
    WatchedFileState,
    WatchedProcess,
    WatchedService,
    Watching,
)
from app.schemas.incidents import IncidentSummary
from app.schemas.security import SecurityEventRead
from app.services.security import security_state
from app.services.telemetry import latest_state

WINDOW = timedelta(minutes=15)
LATE_RATIO = 0.8  # fewer than 80% of the promised reports in the window = late
BACKLOG_SNAPSHOTS = 4  # more than a minute of snapshots waiting at the default interval
NOTABLE_SECURITY = (
    SecurityEventKind.LOGIN_FAILED,
    SecurityEventKind.INVALID_USER,
    SecurityEventKind.SUDO_FAILED,
    SecurityEventKind.PORT_OPENED,
    SecurityEventKind.FILE_CHANGED,
    SecurityEventKind.FILE_CREATED,
    SecurityEventKind.FILE_REMOVED,
)
View = Literal["attention", "all", "not_reporting", "outdated"]
LEVEL_RANK = {"critical": 0, "warning": 1, "info": 2}


def _version_key(version: str | None) -> tuple[int, ...]:
    if not version:
        return ()
    parts = []
    for part in version.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _ago(moment: datetime, now: datetime) -> str:
    seconds = int((now - moment).total_seconds())
    if seconds < 90:
        return f"{seconds} s ago"
    if seconds < 90 * 60:
        return f"{seconds // 60} min ago"
    if seconds < 36 * 3600:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} days ago"


@dataclass
class _Facts:
    """Everything the grouped queries found about one server."""

    server: Server
    group_name: str | None
    agent: Agent | None
    received: int = 0
    collector_errors: list[str] | None = None
    critical: int = 0
    warning: int = 0
    worst_title: str | None = None
    security_24h: int = 0
    pending_incidents: int = 0


async def _gather(
    session: AsyncSession, now: datetime, server_ids: list[uuid.UUID] | None = None
) -> list[_Facts]:
    query = (
        select(Server, ServerGroup.name, Agent)
        .outerjoin(ServerGroup, ServerGroup.id == Server.group_id)
        .outerjoin(Agent, (Agent.server_id == Server.id) & Agent.revoked_at.is_(None))
        .order_by(Server.name)
    )
    if server_ids is not None:
        query = query.where(Server.id.in_(server_ids))
    facts = {
        server.id: _Facts(server=server, group_name=group, agent=agent)
        for server, group, agent in (await session.execute(query)).all()
    }
    if not facts:
        return []
    ids = list(facts)

    # Received and expected are counted over the same span: the window, or less when
    # the agent was installed inside it (so back-filled history is not counted).
    window_start = func.greatest(
        literal(now - WINDOW), func.coalesce(Agent.created_at, literal(now - WINDOW))
    )
    received = await session.execute(
        select(MetricSnapshot.server_id, func.count())
        .join(
            Agent,
            (Agent.server_id == MetricSnapshot.server_id) & Agent.revoked_at.is_(None),
            isouter=True,
        )
        .where(MetricSnapshot.server_id.in_(ids), MetricSnapshot.collected_at >= window_start)
        .group_by(MetricSnapshot.server_id)
    )
    for server_id, count in received.all():
        facts[server_id].received = count

    latest = await session.execute(
        select(MetricSnapshot.server_id, MetricSnapshot.collector_errors)
        .where(MetricSnapshot.server_id.in_(ids))
        .distinct(MetricSnapshot.server_id)
        .order_by(MetricSnapshot.server_id, MetricSnapshot.collected_at.desc())
    )
    for server_id, errors in latest.all():
        facts[server_id].collector_errors = list(errors or [])

    active = (AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED)
    alerts = await session.execute(
        select(Alert.server_id, Alert.severity, Alert.title, Alert.opened_at)
        .where(Alert.server_id.in_(ids), Alert.status.in_(active))
        .order_by(Alert.opened_at.desc())
    )
    for server_id, severity, title, _ in alerts.all():
        f = facts[server_id]
        if severity is Severity.CRITICAL:
            if f.critical == 0:
                f.worst_title = title
            f.critical += 1
        else:
            if f.critical == 0 and f.warning == 0:
                f.worst_title = title
            f.warning += 1

    security = await session.execute(
        select(SecurityEvent.server_id, func.count())
        .where(
            SecurityEvent.server_id.in_(ids),
            SecurityEvent.occurred_at >= now - timedelta(hours=24),
            SecurityEvent.kind.in_(NOTABLE_SECURITY),
        )
        .group_by(SecurityEvent.server_id)
    )
    for server_id, count in security.all():
        facts[server_id].security_24h = count

    incidents = await session.execute(
        select(Incident.server_id, func.count())
        .where(Incident.server_id.in_(ids), Incident.status == IncidentStatus.PENDING_REVIEW)
        .group_by(Incident.server_id)
    )
    for server_id, count in incidents.all():
        if server_id is not None:
            facts[server_id].pending_incidents = count
    return list(facts.values())


def _row(f: _Facts, now: datetime, newest: tuple[int, ...]) -> AgentRow:
    server, agent = f.server, f.agent
    scope: dict[str, Any] = (agent.scope if agent else None) or {}
    interval = scope.get("interval_seconds")
    issues: list[Issue] = []

    expected: int | None = None
    if agent is not None and interval:
        start = max(now - WINDOW, agent.created_at)
        expected = int((now - start).total_seconds() // interval)

    if agent is None:
        issues.append(Issue(kind="no_agent", level="info", text="No agent installed yet"))
    elif server.status is ServerStatus.OFFLINE or agent.last_seen_at is None:
        since = f" since {_ago(agent.last_seen_at, now)}" if agent.last_seen_at else ""
        issues.append(Issue(kind="not_reporting", level="critical", text=f"Not reporting{since}"))
    elif expected and f.received < expected * LATE_RATIO:
        issues.append(
            Issue(
                kind="late_reports",
                level="warning",
                text=f"Only {f.received} of {expected} reports in the last 15 minutes",
            )
        )

    delivery = Delivery.model_validate(agent.delivery) if agent and agent.delivery else None
    if delivery and delivery.dropped_snapshots + delivery.dropped_logs:
        lost = []
        if delivery.dropped_snapshots:
            lost.append(f"{delivery.dropped_snapshots} snapshots")
        if delivery.dropped_logs:
            lost.append(f"{delivery.dropped_logs} log lines")
        issues.append(
            Issue(
                kind="data_lost",
                level="warning",
                text=f"Lost {' and '.join(lost)} while the API was out of reach (since it started)",
            )
        )
    if delivery and delivery.buffered_snapshots > BACKLOG_SNAPSHOTS:
        issues.append(
            Issue(
                kind="backlog",
                level="warning",
                text=f"{delivery.buffered_snapshots} snapshots waiting to be sent",
            )
        )
    if f.collector_errors:
        issues.append(
            Issue(
                kind="collector_errors",
                level="warning",
                text=f"Could not read: {', '.join(f.collector_errors)}",
            )
        )

    if f.critical:
        extra = f" (+{f.critical + f.warning - 1} more)" if f.critical + f.warning > 1 else ""
        issues.append(Issue(kind="alerts", level="critical", text=f"{f.worst_title}{extra}"))
    elif f.warning:
        extra = f" (+{f.warning - 1} more)" if f.warning > 1 else ""
        issues.append(Issue(kind="alerts", level="warning", text=f"{f.worst_title}{extra}"))
    if f.security_24h:
        issues.append(
            Issue(
                kind="security",
                level="warning",
                text=f"{f.security_24h} security events in the last 24 hours",
            )
        )
    if f.pending_incidents:
        noun = "incident" if f.pending_incidents == 1 else "incidents"
        issues.append(
            Issue(
                kind="incidents",
                level="info",
                text=f"{f.pending_incidents} {noun} waiting for review",
            )
        )
    if agent is not None and agent.agent_version and _version_key(agent.agent_version) < newest:
        newest_text = ".".join(str(p) for p in newest)
        issues.append(
            Issue(
                kind="outdated",
                level="info",
                text=f"Agent {agent.agent_version}; the newest in the fleet is {newest_text}",
            )
        )

    issues.sort(key=lambda i: LEVEL_RANK[i.level])
    levels = {i.level for i in issues}
    health: Literal["ok", "warning", "critical", "none"] = (
        "none"
        if agent is None
        else "critical"
        if "critical" in levels
        else "warning"
        if "warning" in levels
        else "ok"
    )
    watching = (
        Watching(
            services=len(scope.get("services", [])),
            processes=len(scope.get("processes", [])),
            log_sources=len(scope.get("log_files", [])) + (1 if scope.get("journald") else 0),
            watched_files=len(scope.get("watched_files", [])),
        )
        if scope
        else None
    )
    return AgentRow(
        server_id=server.id,
        server_name=server.name,
        group_name=f.group_name,
        environment=server.environment,
        server_status=server.status,
        health=health,
        agent_version=agent.agent_version if agent else None,
        hostname=agent.hostname if agent else None,
        last_ip=str(agent.last_ip) if agent and agent.last_ip else None,
        last_seen_at=agent.last_seen_at if agent else None,
        interval_seconds=interval,
        reporting=Reporting(
            window_minutes=int(WINDOW.total_seconds() // 60), received=f.received, expected=expected
        ),
        delivery=delivery,
        watching=watching,
        issues=issues,
    )


def _sort_key(row: AgentRow) -> tuple[int, int, str]:
    order = {"critical": 0, "warning": 1, "none": 2, "ok": 3}
    return (order[row.health], -len(row.issues), row.server_name)


def _matches(row: AgentRow, view: View, q: str | None) -> bool:
    if q:
        needle = q.lower()
        haystack = " ".join(
            filter(None, [row.server_name, row.hostname, row.last_ip, row.group_name])
        ).lower()
        if needle not in haystack:
            return False
    if view == "attention":
        return row.health in ("critical", "warning")
    if view == "not_reporting":
        return any(i.kind in ("not_reporting", "no_agent") for i in row.issues)
    if view == "outdated":
        return any(i.kind == "outdated" for i in row.issues)
    return True


async def list_agents(
    session: AsyncSession,
    *,
    view: View = "attention",
    q: str | None = None,
    group_id: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 50,
    now: datetime | None = None,
) -> AgentPage:
    now = now or datetime.now(UTC)
    facts = await _gather(session, now)
    if group_id is not None:
        facts = [f for f in facts if f.server.group_id == group_id]
    versions = [_version_key(f.agent.agent_version) for f in facts if f.agent]
    newest = max(versions, default=())
    rows = sorted((_row(f, now, newest) for f in facts), key=_sort_key)
    matching = [r for r in rows if _matches(r, view, q)]
    return AgentPage(
        summary=AgentSummary(
            total=len(rows),
            ok=sum(r.health == "ok" for r in rows),
            needs_attention=sum(r.health in ("critical", "warning") for r in rows),
            not_reporting=sum(any(i.kind == "not_reporting" for i in r.issues) for r in rows),
            no_agent=sum(r.health == "none" for r in rows),
            newest_version=".".join(str(p) for p in newest) if newest else None,
        ),
        items=matching[offset : offset + limit],
        total=len(matching),
    )


async def agent_detail(
    session: AsyncSession, server_id: uuid.UUID, now: datetime | None = None
) -> AgentDetail:
    now = now or datetime.now(UTC)
    facts = await _gather(session, now, [server_id])
    if not facts:
        raise NotFoundError("Server not found")
    newest = max(
        (
            _version_key(v)
            for v in (await session.scalars(
                select(Agent.agent_version).where(Agent.revoked_at.is_(None))
            )).all()
        ),
        default=(),
    )  # fmt: skip
    f = facts[0]
    row = _row(f, now, newest)
    agent = f.agent
    scope: dict[str, Any] = (agent.scope if agent else None) or {}

    latest = await latest_state(session, server_id)
    states = {s.name: s.active_state for s in latest.services}
    procs = {p.name: p for p in latest.processes}
    watched_services = scope.get("services") or sorted(states)
    watched_processes = scope.get("processes") or sorted(procs)

    sec = await security_state(session, server_id)
    file_status = {entry["path"]: entry.get("status") for entry in (sec.files if sec else [])}
    change_rows = await session.execute(
        select(SecurityEvent.resource, func.max(SecurityEvent.occurred_at))
        .where(
            SecurityEvent.server_id == server_id,
            SecurityEvent.kind.in_(
                (
                    SecurityEventKind.FILE_CHANGED,
                    SecurityEventKind.FILE_CREATED,
                    SecurityEventKind.FILE_REMOVED,
                )
            ),
        )
        .group_by(SecurityEvent.resource)
    )
    last_changes: dict[str, datetime] = {
        resource: at for resource, at in change_rows.all() if resource is not None
    }
    # A pattern in the configuration ("/home/*/.ssh/authorized_keys") is shown through
    # the files it matched; only a pattern that matched nothing is listed itself.
    configured = scope.get("watched_files", [])
    paths = list(
        dict.fromkeys(
            [
                *(
                    p
                    for p in configured
                    if not any(ch in p for ch in "*?[")
                    or not any(fnmatch.fnmatchcase(f, p) for f in file_status)
                ),
                *file_status,
            ]
        )
    )

    alerts = await session.scalars(
        select(Alert)
        .where(
            Alert.server_id == server_id,
            Alert.status.in_((AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED)),
        )
        .order_by(Alert.opened_at.desc())
    )
    events = await session.scalars(
        select(SecurityEvent)
        .where(SecurityEvent.server_id == server_id, SecurityEvent.kind.in_(NOTABLE_SECURITY))
        .order_by(SecurityEvent.occurred_at.desc(), SecurityEvent.id.desc())
        .limit(15)
    )
    incidents = await session.scalars(
        select(Incident)
        .where(Incident.server_id == server_id, Incident.status == IncidentStatus.PENDING_REVIEW)
        .order_by(Incident.occurred_at.desc())
        .limit(15)
    )
    return AgentDetail(
        row=row,
        machine_id=agent.machine_id if agent else None,
        platform=agent.platform if agent else None,
        platform_release=agent.platform_release if agent else None,
        boot_time=agent.boot_time if agent else None,
        enrolled_at=agent.created_at if agent else None,
        last_report_at=latest.collected_at,
        journald=bool(scope.get("journald")),
        auth_events=bool(scope.get("auth_events")),
        security=bool(scope.get("security")),
        log_files=list(scope.get("log_files", [])),
        services=[
            WatchedService(name=name, state=states.get(name), ok=states.get(name) == "active")
            for name in watched_services
        ],
        processes=[
            WatchedProcess(
                name=name,
                running=procs[name].running if name in procs else None,
                instances=procs[name].instance_count if name in procs else None,
            )
            for name in watched_processes
        ],
        watched_files=[
            WatchedFileState(
                path=path, status=file_status.get(path), last_change_at=last_changes.get(path)
            )
            for path in paths
        ],
        restart_allowed=list((agent.recovery_capabilities or {}).get("restart_service", []))
        if agent
        else [],
        collector_errors=f.collector_errors or [],
        alerts=[  # critical first, newest first within a severity
            AlertRead.model_validate(a).model_copy(update={"server_name": f.server.name})
            for a in sorted(alerts.all(), key=lambda a: a.severity is not Severity.CRITICAL)
        ],
        security_events=[
            SecurityEventRead(
                id=e.id,
                server_id=e.server_id,
                server_name=f.server.name,
                occurred_at=e.occurred_at,
                kind=e.kind,
                user_name=e.user_name,
                source_ip=str(e.source_ip) if e.source_ip else None,
                resource=e.resource,
                message=e.message,
                detail=e.detail,
            )
            for e in events.all()
        ],
        pending_incidents=[IncidentSummary.model_validate(i) for i in incidents.all()],
    )
