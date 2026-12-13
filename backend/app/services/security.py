"""Host security: compare security states, store security events, read them back."""

from __future__ import annotations

import hashlib
import ipaddress
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import SecurityEventKind as Kind
from app.models.security import SecurityEvent, ServerSecurityState
from app.models.server import Server
from app.schemas.agent_api import SecurityEventBatchIn, SecurityStateIn
from app.services.telemetry import decode_log_cursor, encode_log_cursor

# A diff larger than this is truncated: a reinstalled machine must not flood the table.
MAX_EVENTS_PER_DIFF = 200


def _ip(value: str | None) -> str | None:
    """Sessions report a host that may be an IP, a hostname or ':0' (local display)."""
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def port_resource(socket: dict[str, Any]) -> str:
    """IPv4 and IPv6 listeners on the same port are one "port" for people and alerts."""
    return f"tcp/{socket['port']}"


def _event(
    server_id: uuid.UUID,
    at: datetime,
    kind: Kind,
    message: str,
    *,
    resource: str | None = None,
    user: str | None = None,
    source_ip: str | None = None,
    detail: dict[str, Any] | None = None,
    identity: str = "",
) -> dict[str, Any]:
    key = hashlib.sha256(f"{kind}|{resource}|{identity}|{at.isoformat()}".encode()).hexdigest()[:40]
    return {
        "server_id": server_id,
        "occurred_at": at,
        "kind": kind,
        "user_name": user,
        "source_ip": source_ip,
        "resource": resource,
        "message": message,
        "detail": detail or {},
        "dedup_key": key,
    }


def diff_states(
    server_id: uuid.UUID, at: datetime, old: dict[str, list[dict[str, Any]]], new: SecurityStateIn
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    new_state = new.model_dump(mode="json")

    def session_key(s: dict[str, Any]) -> tuple[Any, ...]:
        # Start time to the minute: a session is the same session even if the reported
        # start jitters by a few seconds between reports.
        started = datetime.fromisoformat(s["started_at"]).replace(second=0, microsecond=0)
        return (s["user"], s.get("terminal"), s.get("host"), started)

    old_sessions = {session_key(s): s for s in old["sessions"]}
    new_sessions = {session_key(s): s for s in new_state["sessions"]}
    for key in new_sessions.keys() - old_sessions.keys():
        s = new_sessions[key]
        where = f" from {s['host']}" if s.get("host") else ""
        events.append(
            _event(
                server_id,
                at,
                Kind.SESSION_OPENED,
                f"{s['user']} logged in{where} ({s.get('terminal') or 'no tty'})",
                resource=s.get("terminal"),
                user=s["user"],
                source_ip=_ip(s.get("host")),
                identity=str(key),
            )
        )
    for key in old_sessions.keys() - new_sessions.keys():
        s = old_sessions[key]
        events.append(
            _event(
                server_id,
                at,
                Kind.SESSION_CLOSED,
                f"{s['user']} logged out ({s.get('terminal') or 'no tty'})",
                resource=s.get("terminal"),
                user=s["user"],
                source_ip=_ip(s.get("host")),
                identity=str(key),
            )
        )

    def socket_key(s: dict[str, Any]) -> tuple[Any, ...]:
        return (s["protocol"], s["address"], s["port"])

    old_ports = {socket_key(s): s for s in old["listening"]}
    new_ports = {socket_key(s): s for s in new_state["listening"]}
    for key in sorted(new_ports.keys() - old_ports.keys()):
        s = new_ports[key]
        by = f" by {s['process']}" if s.get("process") else ""
        events.append(
            _event(
                server_id,
                at,
                Kind.PORT_OPENED,
                f"Started listening on {s['address']}:{s['port']}{by}",
                resource=port_resource(s),
                detail={k: s.get(k) for k in ("address", "process", "pid", "protocol")},
                identity=str(key),
            )
        )
    for key in sorted(old_ports.keys() - new_ports.keys()):
        s = old_ports[key]
        events.append(
            _event(
                server_id,
                at,
                Kind.PORT_CLOSED,
                f"Stopped listening on {s['address']}:{s['port']}",
                resource=port_resource(s),
                detail={k: s.get(k) for k in ("address", "process", "protocol")},
                identity=str(key),
            )
        )

    old_files = {f["path"]: f for f in old["files"]}
    new_files = {f["path"]: f for f in new_state["files"]}
    for path in sorted(old_files.keys() | new_files.keys()):
        before, after = old_files.get(path), new_files.get(path)
        was = before["status"] if before else "missing"
        now = after["status"] if after else "missing"
        if was == "ok" and now == "ok" and before and after and before["sha256"] != after["sha256"]:
            kind, verb = Kind.FILE_CHANGED, "changed"
        elif was == "missing" and now == "ok":
            kind, verb = Kind.FILE_CREATED, "was created"
        elif was == "ok" and now == "missing":
            kind, verb = Kind.FILE_REMOVED, "was removed"
        else:
            continue  # unchanged, or readability changed (permissions), not content
        events.append(
            _event(
                server_id,
                at,
                kind,
                f"{path} {verb}",
                resource=path,
                detail={
                    "before": (before or {}).get("sha256"),
                    "after": (after or {}).get("sha256"),
                    "size_before": (before or {}).get("size_bytes"),
                    "size_after": (after or {}).get("size_bytes"),
                },
                identity=f"{(before or {}).get('sha256')}>{(after or {}).get('sha256')}",
            )
        )
    return events[:MAX_EVENTS_PER_DIFF]


async def apply_security_state(
    session: AsyncSession, server_id: uuid.UUID, collected_at: datetime, state: SecurityStateIn
) -> int:
    """Record what changed since the last state, then store the new one.

    The first state is the baseline: no events, or every port and file of a new server
    would look "new". A state older than the stored one (a backlog arriving late) is
    ignored, so the comparison always moves forward in time.
    """
    current = await session.scalar(
        select(ServerSecurityState)
        .where(ServerSecurityState.server_id == server_id)
        .with_for_update()
    )
    fresh = state.model_dump(mode="json")
    if current is None:
        session.add(
            ServerSecurityState(
                server_id=server_id,
                collected_at=collected_at,
                baseline_at=collected_at,
                sessions=fresh["sessions"],
                listening=fresh["listening"],
                files=fresh["files"],
            )
        )
        return 0
    if collected_at <= current.collected_at:
        return 0
    old = {"sessions": current.sessions, "listening": current.listening, "files": current.files}
    events = diff_states(server_id, collected_at, old, state)
    current.collected_at = collected_at
    current.sessions = fresh["sessions"]
    current.listening = fresh["listening"]
    current.files = fresh["files"]
    if not events:
        return 0
    result = await session.execute(
        pg_insert(SecurityEvent)
        .values(events)
        .on_conflict_do_nothing(index_elements=["server_id", "dedup_key"])
        .returning(SecurityEvent.id)
    )
    return len(result.scalars().all())


async def ingest_security_events(
    session: AsyncSession, server_id: uuid.UUID, batch: SecurityEventBatchIn
) -> tuple[int, int]:
    rows = [
        {
            "server_id": server_id,
            "occurred_at": e.occurred_at,
            "kind": Kind(e.kind),
            "user_name": e.user,
            "source_ip": str(e.source_ip) if e.source_ip else None,
            "resource": None,
            "message": e.message,
            "detail": e.detail,
            "dedup_key": e.dedup_key,
        }
        for e in batch.events
    ]
    result = await session.execute(
        pg_insert(SecurityEvent)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["server_id", "dedup_key"])
        .returning(SecurityEvent.id)
    )
    accepted = len(result.scalars().all())
    return accepted, len(rows) - accepted


async def security_state(session: AsyncSession, server_id: uuid.UUID) -> ServerSecurityState | None:
    return await session.get(ServerSecurityState, server_id)


async def count_events(session: AsyncSession, **filters: Any) -> int:
    conditions = [getattr(SecurityEvent, k) == v for k, v in filters.items()]
    return int(
        await session.scalar(select(func.count()).select_from(SecurityEvent).where(*conditions))
        or 0
    )


# ---------------------------------------------------------------- reading

FAILURE_KINDS = (Kind.LOGIN_FAILED, Kind.INVALID_USER)


async def top_sources(
    session: AsyncSession, since: datetime, server_id: uuid.UUID | None = None, limit: int = 10
) -> list[dict[str, Any]]:
    conditions = [
        SecurityEvent.kind.in_(FAILURE_KINDS),
        SecurityEvent.source_ip.is_not(None),
        SecurityEvent.occurred_at >= since,
    ]
    if server_id is not None:
        conditions.append(SecurityEvent.server_id == server_id)
    rows = await session.execute(
        select(
            func.host(SecurityEvent.source_ip),
            func.count(),
            func.count(func.distinct(SecurityEvent.server_id)),
            func.array_agg(func.distinct(SecurityEvent.user_name)),
            func.max(SecurityEvent.occurred_at),
        )
        .where(*conditions)
        .group_by(SecurityEvent.source_ip)
        .order_by(func.count().desc())
        .limit(limit)
    )
    return [
        {
            "source_ip": ip,
            "failures": n,
            "servers": servers,
            "users_tried": sorted(u for u in users if u)[:10],
            "last_seen": last,
        }
        for ip, n, servers, users, last in rows.all()
    ]


async def server_security(
    session: AsyncSession, server_id: uuid.UUID, now: datetime
) -> dict[str, Any]:
    state = await session.get(ServerSecurityState, server_id)
    since = now - timedelta(hours=24)
    recent = await session.execute(
        select(SecurityEvent.kind, SecurityEvent.resource).where(
            SecurityEvent.server_id == server_id,
            SecurityEvent.occurred_at >= since,
            SecurityEvent.kind.in_((Kind.PORT_OPENED, Kind.FILE_CHANGED, Kind.FILE_CREATED)),
        )
    )
    ports: set[str | None] = set()
    files: set[str | None] = set()
    for kind, resource in recent.all():
        (ports if kind is Kind.PORT_OPENED else files).add(resource)
    failed = await session.scalar(
        select(func.count())
        .select_from(SecurityEvent)
        .where(
            SecurityEvent.server_id == server_id,
            SecurityEvent.kind.in_(FAILURE_KINDS),
            SecurityEvent.occurred_at >= since,
        )
    )
    return {
        "collected_at": state.collected_at if state else None,
        "baseline_at": state.baseline_at if state else None,
        "sessions": state.sessions if state else [],
        "listening": state.listening if state else [],
        "files": state.files if state else [],
        "recent_ports": sorted(p for p in ports if p),
        "recent_files": sorted(f for f in files if f),
        "failed_logins_24h": int(failed or 0),
        "top_sources": await top_sources(session, since, server_id),
    }


async def list_events(
    session: AsyncSession,
    *,
    server_id: uuid.UUID | None,
    kinds: list[Kind] | None,
    source_ip: str | None,
    cursor: str | None,
    limit: int,
) -> dict[str, Any]:
    conditions = []
    if server_id is not None:
        conditions.append(SecurityEvent.server_id == server_id)
    if kinds:
        conditions.append(SecurityEvent.kind.in_(kinds))
    if source_ip:
        conditions.append(func.host(SecurityEvent.source_ip) == source_ip)
    if cursor:
        at, last_id = decode_log_cursor(cursor)
        conditions.append(
            tuple_(SecurityEvent.occurred_at, SecurityEvent.id)
            < tuple_(literal(at), literal(last_id))
        )
    rows = (
        await session.execute(
            select(SecurityEvent, Server.name)
            .join(Server, Server.id == SecurityEvent.server_id)
            .where(*conditions)
            .order_by(SecurityEvent.occurred_at.desc(), SecurityEvent.id.desc())
            .limit(limit + 1)
        )
    ).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [
        {
            "id": e.id,
            "server_id": e.server_id,
            "server_name": name,
            "occurred_at": e.occurred_at,
            "kind": e.kind,
            "user_name": e.user_name,
            "source_ip": str(e.source_ip) if e.source_ip else None,
            "resource": e.resource,
            "message": e.message,
            "detail": e.detail,
        }
        for e, name in rows
    ]
    next_cursor = (
        encode_log_cursor(rows[-1][0].occurred_at, rows[-1][0].id) if has_more and rows else None
    )
    return {"items": items, "next_cursor": next_cursor}


async def fleet_security(session: AsyncSession, now: datetime, hours: int = 24) -> dict[str, Any]:
    since = now - timedelta(hours=hours)
    rows = await session.execute(
        select(SecurityEvent.kind, func.count())
        .where(SecurityEvent.occurred_at >= since)
        .group_by(SecurityEvent.kind)
    )
    counts = {str(kind): int(n) for kind, n in rows.all()}
    states = await session.execute(
        select(ServerSecurityState.sessions, Server.id, Server.name).join(
            Server, Server.id == ServerSecurityState.server_id
        )
    )
    sessions = [
        {**s, "server_id": str(server_id), "server_name": name}
        for sess, server_id, name in states.all()
        for s in sess
    ]
    return {
        "window_hours": hours,
        "counts": counts,
        "top_sources": await top_sources(session, since),
        "sessions": sessions,
    }
