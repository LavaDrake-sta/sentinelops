"""Alert engine scenarios against a real database, with data sent through the agent API."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.engine import evaluate_all
from app.models import Alert
from app.models.alerts import AlertRule
from app.models.enums import (
    AlertMetric,
    AlertStatus,
    Comparison,
    DetectionMethod,
    ServerStatus,
    Severity,
)
from app.models.server import Server
from tests.integration.factories import metrics_batch
from tests.integration.test_ingestion import bearer, issue_token, new_server

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)


class Fleet:
    """Registers servers and sends their metrics through the real agent endpoint."""

    def __init__(self, api: AsyncClient) -> None:
        self.api = api
        self.tokens: dict[str, str] = {}
        self.ids: dict[str, uuid.UUID] = {}

    async def add(self, name: str, **extra: Any) -> uuid.UUID:
        server = await new_server(self.api, name, **extra)
        self.ids[name] = uuid.UUID(server["id"])
        self.tokens[name] = await issue_token(self.api, server["id"])
        return self.ids[name]

    async def report(
        self, name: str, start: datetime, minutes: float, *, every: int = 15, **snap: Any
    ) -> None:
        count = int(minutes * 60 / every)
        times = [start + timedelta(seconds=every * i) for i in range(count)]
        for i in range(0, len(times), 400):
            response = await self.api.post(
                "/api/agent/v1/metrics",
                json=metrics_batch(times[i : i + 400], machine_id=f"machine-{name}-0001", **snap),
                headers=bearer(self.tokens[name]),
            )
            assert response.status_code == 202, response.text


def rule(**kw: Any) -> AlertRule:
    defaults: dict[str, Any] = {
        "name": "test rule",
        "detection": DetectionMethod.THRESHOLD,
        "severity": Severity.CRITICAL,
        "cooldown_seconds": 0,
    }
    return AlertRule(**{**defaults, **kw})


async def active(session: AsyncSession) -> list[Alert]:
    rows = await session.scalars(select(Alert).where(Alert.status != AlertStatus.RESOLVED))
    return list(rows.all())


async def status_of(session: AsyncSession, server_id: uuid.UUID) -> ServerStatus:
    value = await session.scalar(select(Server.status).where(Server.id == server_id))
    assert value is not None
    return value


async def test_cpu_over_threshold_for_the_whole_duration_opens_one_alert_then_resolves(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    web = await fleet.add("web-1")
    db_session.add(
        rule(
            metric=AlertMetric.CPU_PERCENT,
            comparison=Comparison.GT,
            threshold=90,
            duration_seconds=300,
        )
    )
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=6), 6, cpu=95)

    report = await evaluate_all(db_session, now=NOW)
    again = await evaluate_all(db_session, now=NOW + timedelta(seconds=30))

    alerts = await active(db_session)
    assert len(report.opened) == 1 and again.opened == []  # deduplicated
    assert len(alerts) == 1
    assert alerts[0].title == "web-1: CPU 95% (> 90% for 5 min)"
    assert await status_of(db_session, web) is ServerStatus.CRITICAL

    # CPU drops: the window now holds cool samples, the condition no longer holds.
    await fleet.report("web-1", NOW, 2, cpu=20)
    cleared = await evaluate_all(db_session, now=NOW + timedelta(minutes=2))

    assert [a.title for a in cleared.resolved] == ["web-1: CPU 95% (> 90% for 5 min)"]
    assert await active(db_session) == []
    assert await status_of(db_session, web) is ServerStatus.HEALTHY


async def test_short_spike_does_not_fire_a_duration_rule(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    db_session.add(
        rule(
            metric=AlertMetric.CPU_PERCENT,
            comparison=Comparison.GT,
            threshold=90,
            duration_seconds=300,
        )
    )
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=6), 4, cpu=20)
    await fleet.report("web-1", NOW - timedelta(minutes=2), 2, cpu=99)

    report = await evaluate_all(db_session, now=NOW)

    assert report.opened == []


async def test_service_down_names_the_unit_and_respects_the_filter(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    db_session.add_all(
        [
            rule(metric=AlertMetric.SERVICE_DOWN, duration_seconds=30, resource_filter="nginx*"),
            rule(metric=AlertMetric.SERVICE_DOWN, duration_seconds=30, resource_filter="ssh*"),
        ]
    )
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1, nginx_active=False)

    report = await evaluate_all(db_session, now=NOW)

    assert [a.title for a in report.opened] == ["web-1 nginx.service: service is down"]
    assert (await active(db_session))[0].resource_key == "nginx.service"


async def test_a_short_rule_fires_whatever_the_agents_phase(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    """Regression (real AWS deployment): 15 s reports, a 30 s rule, evaluated every 30 s.

    Samples at -50, -35, -20, -5 s. Looking back exactly 30 s sees -20 and -5 only; the
    oldest is 20 s old, short of the duration, and with this phase it stays so on every
    cycle: the alert never opened although nginx had been down for minutes.
    """
    fleet = Fleet(api)
    await fleet.add("web-1")
    db_session.add(rule(metric=AlertMetric.SERVICE_DOWN, duration_seconds=30))
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(seconds=50), 1, nginx_active=False)

    report = await evaluate_all(db_session, now=NOW)

    assert [a.title for a in report.opened] == ["web-1 nginx.service: service is down"]


async def test_a_short_rule_does_not_fire_before_its_duration(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    db_session.add(rule(metric=AlertMetric.SERVICE_DOWN, duration_seconds=30))
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(seconds=60), 0.5)  # up at -60, -45
    await fleet.report("web-1", NOW - timedelta(seconds=25), 0.5, nginx_active=False)  # -25, -10

    assert (await evaluate_all(db_session, now=NOW)).opened == []  # down for 25 s only


async def test_offline_server_gets_a_heartbeat_alert_and_keeps_its_other_alerts(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    web = await fleet.add("web-1")
    db_session.add_all(
        [
            rule(metric=AlertMetric.HEARTBEAT),
            rule(
                metric=AlertMetric.DISK_PERCENT,
                comparison=Comparison.GT,
                threshold=90,
                severity=Severity.WARNING,
            ),
        ]
    )
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1, disk=97)
    await evaluate_all(db_session, now=NOW)
    assert [a.title for a in await active(db_session)] == ["web-1 /: Disk 97% (> 90%)"]

    await db_session.execute(
        update(Server).where(Server.id == web).values(status=ServerStatus.OFFLINE)
    )
    await db_session.commit()
    report = await evaluate_all(db_session, now=NOW + timedelta(minutes=5))

    titles = sorted(a.title for a in await active(db_session))
    assert [a.title for a in report.opened] == ["web-1: agent stopped reporting"]
    # No data from an offline server is not proof the disk got emptier.
    assert titles == ["web-1 /: Disk 97% (> 90%)", "web-1: agent stopped reporting"]
    assert await status_of(db_session, web) is ServerStatus.OFFLINE  # heartbeat owns this


async def test_cooldown_stops_an_alert_from_flapping(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    db_session.add(
        rule(
            metric=AlertMetric.DISK_PERCENT,
            comparison=Comparison.GT,
            threshold=90,
            cooldown_seconds=600,
        )
    )
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1, disk=95)
    assert len((await evaluate_all(db_session, now=NOW)).opened) == 1

    await fleet.report("web-1", NOW, 0.5, disk=80)
    assert len((await evaluate_all(db_session, now=NOW + timedelta(seconds=30))).resolved) == 1

    await fleet.report("web-1", NOW + timedelta(seconds=30), 0.5, disk=95)
    reopened = await evaluate_all(db_session, now=NOW + timedelta(seconds=60))
    assert reopened.opened == []  # within 10 minutes of resolving


async def test_group_below_minimum_raises_a_group_alert_until_it_recovers(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    group = (
        await api.post("/api/v1/server-groups", json={"name": "shop", "min_healthy_servers": 2})
    ).json()
    fleet = Fleet(api)
    a = await fleet.add("web-1", group_id=group["id"])
    await fleet.add("web-2", group_id=group["id"])
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1)
    await fleet.report("web-2", NOW - timedelta(minutes=1), 1)
    assert (await evaluate_all(db_session, now=NOW)).opened == []

    await db_session.execute(
        update(Server).where(Server.id == a).values(status=ServerStatus.OFFLINE)
    )
    await db_session.commit()
    report = await evaluate_all(db_session, now=NOW)
    assert [x.title for x in report.opened] == ["shop: only 1 of 2 servers up (needs 2)"]

    await fleet.report("web-1", NOW, 0.5)  # comes back -> healthy again
    recovered = await evaluate_all(db_session, now=NOW + timedelta(seconds=30))
    assert [x.title for x in recovered.resolved] == ["shop: only 1 of 2 servers up (needs 2)"]


async def test_disabling_a_rule_resolves_its_alerts(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("web-1")
    disk = rule(metric=AlertMetric.DISK_PERCENT, comparison=Comparison.GT, threshold=90)
    db_session.add(disk)
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1, disk=99)
    await evaluate_all(db_session, now=NOW)

    disk.enabled = False
    await db_session.commit()
    report = await evaluate_all(db_session, now=NOW)

    assert len(report.resolved) == 1 and await active(db_session) == []


async def test_anomaly_fires_on_a_server_that_is_unusually_busy_for_itself(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    fleet = Fleet(api)
    await fleet.add("quiet")  # normally ~10% CPU, now 60%
    await fleet.add("busy")  # normally ~60% CPU, still 60%
    db_session.add(
        rule(
            metric=AlertMetric.CPU_PERCENT,
            detection=DetectionMethod.ANOMALY,
            comparison=Comparison.GT,
            sensitivity=4,
            duration_seconds=600,
            severity=Severity.WARNING,
        )
    )
    await db_session.commit()
    # ~3 hours of history, one sample a minute cycling 10/11/12 (and 60/61/62).
    start = NOW - timedelta(hours=3)
    for offset in range(3):
        at = start + timedelta(minutes=offset)
        await fleet.report("quiet", at, 170, every=180, cpu=10 + offset)
        await fleet.report("busy", at, 170, every=180, cpu=60 + offset)
    await fleet.report("quiet", NOW - timedelta(minutes=10), 10, every=30, cpu=60)
    await fleet.report("busy", NOW - timedelta(minutes=10), 10, every=30, cpu=60)

    report = await evaluate_all(db_session, now=NOW)

    assert [a.title for a in report.opened] == ["quiet: CPU 60%, unusually above its normal 11%"]
    details = (await active(db_session))[0].details
    assert details["score"] >= 4 and details["baseline_minutes"] >= 60


async def test_a_server_with_a_critical_alert_still_counts_as_up_for_its_group(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    group = (
        await api.post("/api/v1/server-groups", json={"name": "shop", "min_healthy_servers": 2})
    ).json()
    fleet = Fleet(api)
    await fleet.add("web-1", group_id=group["id"])
    await fleet.add("web-2", group_id=group["id"])
    db_session.add(rule(metric=AlertMetric.DISK_PERCENT, comparison=Comparison.GT, threshold=90))
    await db_session.commit()
    await fleet.report("web-1", NOW - timedelta(minutes=1), 1, disk=99)  # critical, still serving
    await fleet.report("web-2", NOW - timedelta(minutes=1), 1)

    report = await evaluate_all(db_session, now=NOW)

    assert [a.title for a in report.opened] == ["web-1 /: Disk 99% (> 90%)"]  # no group alert
