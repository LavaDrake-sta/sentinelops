"""Reading and acting on alerts; managing alert rules."""

import uuid
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models.alerts import Alert, AlertRule
from app.models.enums import AlertStatus, Severity
from app.models.incidents import Incident
from app.models.server import Server, ServerGroup
from app.schemas.alerts import (
    AlertRead,
    AlertRuleCreate,
    AlertRuleRead,
    AlertRuleUpdate,
    validate_rule,
)
from app.schemas.common import Page


class RuleValidationError(AppError):
    status_code = 422
    code = "validation_error"


async def list_alerts(
    session: AsyncSession,
    *,
    state: str,
    server_id: uuid.UUID | None,
    severity: Severity | None,
    limit: int,
    offset: int,
) -> Page[AlertRead]:
    conditions = []
    if state == "active":
        conditions.append(Alert.status != AlertStatus.RESOLVED)
    elif state != "all":
        conditions.append(Alert.status == AlertStatus(state))
    if server_id is not None:
        conditions.append(Alert.server_id == server_id)
    if severity is not None:
        conditions.append(Alert.severity == severity)

    total = await session.scalar(select(func.count()).select_from(Alert).where(*conditions))
    # Active: critical first, then newest. History: newest resolved first.
    order = (
        [Alert.severity.desc(), Alert.opened_at.desc()]
        if state == "active"
        else [func.coalesce(Alert.resolved_at, Alert.opened_at).desc()]
    )
    rows = await session.execute(
        select(Alert, Server.name, ServerGroup.name, Incident.id)
        .outerjoin(Server, Server.id == Alert.server_id)
        .outerjoin(ServerGroup, ServerGroup.id == Alert.group_id)
        .outerjoin(Incident, Incident.alert_id == Alert.id)
        .where(*conditions)
        .order_by(*order, Alert.id)
        .limit(limit)
        .offset(offset)
    )
    items = [
        AlertRead.model_validate(alert).model_copy(
            update={
                "server_name": server_name,
                "group_name": group_name,
                "incident_id": incident_id,
            }
        )
        for alert, server_name, group_name, incident_id in rows.all()
    ]
    return Page(items=items, total=int(total or 0), limit=limit, offset=offset)


async def _get_alert(session: AsyncSession, alert_id: uuid.UUID) -> Alert:
    alert = await session.get(Alert, alert_id)
    if alert is None:
        raise NotFoundError("Alert not found")
    return alert


async def acknowledge(
    session: AsyncSession, alert_id: uuid.UUID, user_id: uuid.UUID | None = None
) -> Alert:
    """ "Someone is looking at it": it stays active (and keeps the server's status) but
    stops looking unattended."""
    alert = await _get_alert(session, alert_id)
    if alert.status is AlertStatus.RESOLVED:
        raise ConflictError("This alert is already resolved")
    if alert.status is AlertStatus.OPEN:
        alert.status = AlertStatus.ACKNOWLEDGED
        alert.acknowledged_at = datetime.now(UTC)
        alert.acknowledged_by_id = user_id
        await session.commit()
    return alert


async def resolve(
    session: AsyncSession, alert_id: uuid.UUID, user_id: uuid.UUID | None = None
) -> Alert:
    """Manual resolve. If the condition still holds, the engine opens a new alert after
    the rule's cooldown - resolving does not silence a real problem for good."""
    alert = await _get_alert(session, alert_id)
    if alert.status is not AlertStatus.RESOLVED:
        alert.status = AlertStatus.RESOLVED
        alert.resolved_at = datetime.now(UTC)
        alert.resolved_by_id = user_id
        await session.commit()
    return alert


async def list_rules(session: AsyncSession) -> list[AlertRuleRead]:
    counts: dict[uuid.UUID | None, int] = {
        rule_id: n
        for rule_id, n in (
            await session.execute(
                select(Alert.rule_id, func.count())
                .where(Alert.status != AlertStatus.RESOLVED, Alert.rule_id.is_not(None))
                .group_by(Alert.rule_id)
            )
        ).all()
    }
    rules = (
        await session.scalars(select(AlertRule).order_by(AlertRule.metric, AlertRule.name))
    ).all()
    return [
        AlertRuleRead.model_validate(r).model_copy(update={"active_alerts": counts.get(r.id, 0)})
        for r in rules
    ]


async def create_rule(
    session: AsyncSession, body: AlertRuleCreate, user_id: uuid.UUID | None = None
) -> AlertRule:
    if body.server_id and await session.get(Server, body.server_id) is None:
        raise NotFoundError("Server not found")
    if body.group_id and await session.get(ServerGroup, body.group_id) is None:
        raise NotFoundError("Server group not found")
    rule = AlertRule(**body.model_dump(), created_by_id=user_id)
    session.add(rule)
    await session.commit()
    return rule


async def _get_rule(session: AsyncSession, rule_id: uuid.UUID) -> AlertRule:
    rule = await session.get(AlertRule, rule_id)
    if rule is None:
        raise NotFoundError("Alert rule not found")
    return rule


async def _resolve_rule_alerts(session: AsyncSession, rule: AlertRule) -> None:
    now = datetime.now(UTC)
    for alert in (
        await session.scalars(
            select(Alert).where(Alert.rule_id == rule.id, Alert.status != AlertStatus.RESOLVED)
        )
    ).all():
        alert.status = AlertStatus.RESOLVED
        alert.resolved_at = now


async def update_rule(
    session: AsyncSession, rule_id: uuid.UUID, body: AlertRuleUpdate
) -> AlertRule:
    rule = await _get_rule(session, rule_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(rule, key, value)
    try:
        validate_rule(
            rule.metric,
            rule.detection,
            rule.comparison,
            rule.threshold,
            rule.sensitivity,
            rule.server_id,
            rule.group_id,
        )
    except (ValueError, ValidationError) as exc:
        await session.rollback()
        raise RuleValidationError(str(exc)) from exc
    if body.model_fields_set - {"name", "description", "enabled"}:
        # The condition changed: alerts opened under the old one are no longer meaningful.
        await _resolve_rule_alerts(session, rule)
    if body.enabled is False:
        await _resolve_rule_alerts(session, rule)
    await session.commit()
    return rule


async def delete_rule(session: AsyncSession, rule_id: uuid.UUID) -> None:
    rule = await _get_rule(session, rule_id)
    # Resolve first: an unresolved rule alert must point at its rule (CHECK constraint),
    # and history keeps resolved alerts with rule_id set to NULL.
    await _resolve_rule_alerts(session, rule)
    await session.flush()
    await session.delete(rule)
    await session.commit()
