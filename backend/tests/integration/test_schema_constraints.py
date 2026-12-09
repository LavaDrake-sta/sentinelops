"""Rules the database itself enforces - they hold even if application code has a bug."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Agent, Alert, AlertRule, AuditLog, EnrollmentToken, Server, ServerGroup
from app.models.enums import ActorType, AlertMetric, AlertStatus, Comparison, Severity

pytestmark = pytest.mark.integration


async def make_server(session: AsyncSession, name: str) -> Server:
    server = Server(name=name)
    session.add(server)
    await session.commit()  # releases a SAVEPOINT; the outer test transaction still rolls back
    return server


def make_agent(server: Server, *, machine_id: str | None = None) -> Agent:
    token = uuid.uuid4().hex
    return Agent(
        server_id=server.id, token_hash=token * 2, token_prefix=token[:8], machine_id=machine_id
    )


async def expect_integrity_error(session: AsyncSession, constraint: str) -> None:
    """Flush, expect the named constraint to fire, then roll back to the last commit."""
    with pytest.raises(IntegrityError) as excinfo:
        await session.flush()
    assert constraint in str(excinfo.value)
    await session.rollback()


# ---------------------------------------------------------------- one agent per server


async def test_server_cannot_have_two_active_agents(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    db_session.add(make_agent(server))
    await db_session.commit()

    db_session.add(make_agent(server))

    await expect_integrity_error(db_session, "uq_agents_active_server")


async def test_revoked_agent_allows_a_replacement(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    old = make_agent(server)
    db_session.add(old)
    await db_session.flush()

    old.revoked_at = datetime.now(UTC)  # token rotation: revoke, then issue a new one
    db_session.add(make_agent(server))
    await db_session.flush()  # no error


async def test_one_machine_cannot_report_as_two_servers(db_session: AsyncSession) -> None:
    web1 = await make_server(db_session, "web-1")
    web2 = await make_server(db_session, "web-2")
    db_session.add(make_agent(web1, machine_id="machine-abc"))
    await db_session.commit()

    db_session.add(make_agent(web2, machine_id="machine-abc"))

    await expect_integrity_error(db_session, "uq_agents_active_machine")


# ---------------------------------------------------------------- alert deduplication


async def test_only_one_unresolved_alert_per_problem(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    rule = AlertRule(
        name="CPU high",
        metric=AlertMetric.CPU_PERCENT,
        comparison=Comparison.GT,
        threshold=90,
        severity=Severity.CRITICAL,
    )
    db_session.add(rule)
    await db_session.commit()
    # Plain values: after a rollback the ORM objects are expired, and reloading them
    # lazily would be synchronous IO, which async SQLAlchemy forbids.
    rule_id, server_id = rule.id, server.id
    key = f"rule:{rule_id}:{server_id}:"

    def alert(**kw: object) -> Alert:
        return Alert(
            rule_id=rule_id,
            server_id=server_id,
            dedup_key=key,
            severity=Severity.CRITICAL,
            title="CPU high",
            **kw,
        )

    first = alert()
    db_session.add(first)
    await db_session.commit()
    db_session.add(alert())
    await expect_integrity_error(db_session, "uq_alerts_active_dedup")

    # Once resolved, the same problem may raise a new alert.
    await db_session.refresh(first)  # the rollback expired it; reload explicitly (async)
    first.status = AlertStatus.RESOLVED
    first.resolved_at = datetime.now(UTC)
    db_session.add(alert())
    await db_session.flush()


async def test_threshold_rule_requires_threshold_and_comparison(db_session: AsyncSession) -> None:
    db_session.add(AlertRule(name="bad", metric=AlertMetric.CPU_PERCENT, severity=Severity.WARNING))

    await expect_integrity_error(db_session, "ck_alert_rules_threshold_rule_complete")


async def test_rule_cannot_target_a_server_and_a_group_at_once(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    group = ServerGroup(name="my-app")
    db_session.add(group)
    await db_session.commit()
    db_session.add(
        AlertRule(
            name="x",
            metric=AlertMetric.HEARTBEAT,
            severity=Severity.CRITICAL,
            server_id=server.id,
            group_id=group.id,
        )
    )

    await expect_integrity_error(db_session, "ck_alert_rules_single_scope")


# ---------------------------------------------------------------- metrics idempotency


async def test_same_snapshot_twice_is_rejected(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    insert = text(
        "INSERT INTO metric_snapshots (server_id, collected_at, uptime_seconds)"
        " VALUES (:s, :t, 10) ON CONFLICT (server_id, collected_at) DO NOTHING"
    )

    first = await db_session.execute(insert, {"s": server.id, "t": at})
    again = await db_session.execute(insert, {"s": server.id, "t": at})

    assert first.rowcount == 1  # type: ignore[attr-defined]
    assert again.rowcount == 0  # type: ignore[attr-defined]


async def test_percent_out_of_range_is_rejected(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    snapshot_id = await db_session.scalar(
        text(
            "INSERT INTO metric_snapshots (server_id, collected_at, uptime_seconds)"
            " VALUES (:s, now(), 1) RETURNING id"
        ),
        {"s": server.id},
    )

    with pytest.raises(IntegrityError, match="ck_cpu_metrics_percent_range"):
        await db_session.execute(
            text(
                "INSERT INTO cpu_metrics (snapshot_id, server_id, collected_at, percent,"
                " per_core, core_count) VALUES (:id, :s, now(), 150, '{}', 1)"
            ),
            {"id": snapshot_id, "s": server.id},
        )


async def test_deleting_a_server_removes_its_metrics(db_session: AsyncSession) -> None:
    server = await make_server(db_session, "web-1")
    await db_session.execute(
        text(
            "INSERT INTO metric_snapshots (server_id, collected_at, uptime_seconds)"
            " VALUES (:s, now(), 1)"
        ),
        {"s": server.id},
    )

    await db_session.delete(server)
    await db_session.flush()

    remaining = await db_session.scalar(text("SELECT count(*) FROM metric_snapshots"))
    assert remaining == 0


# ---------------------------------------------------------------- enrollment tokens


async def test_enrollment_token_cannot_exceed_max_uses(db_session: AsyncSession) -> None:
    db_session.add(
        EnrollmentToken(
            token_hash="a" * 64,
            token_prefix="sk_join_a",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            max_uses=3,
            use_count=4,
        )
    )

    await expect_integrity_error(db_session, "ck_enrollment_tokens_use_count_within_limit")


# ---------------------------------------------------------------- audit log


async def test_audit_log_is_append_only(db_session: AsyncSession) -> None:
    db_session.add(AuditLog(actor_type=ActorType.SYSTEM, action="test.event", success=True))
    await db_session.commit()

    with pytest.raises(DBAPIError, match="append-only"):
        await db_session.execute(text("UPDATE audit_logs SET action = 'tampered'"))
    await db_session.rollback()

    with pytest.raises(DBAPIError, match="append-only"):
        await db_session.execute(text("DELETE FROM audit_logs"))
