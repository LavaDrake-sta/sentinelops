"""Alerts (operators act on them) and alert rules (admins manage them)."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Admin, Operator
from app.db.session import get_session
from app.models.enums import Severity
from app.schemas.alerts import AlertRead, AlertRuleCreate, AlertRuleRead, AlertRuleUpdate
from app.schemas.common import Page
from app.services import alerts as service
from app.services import audit

router = APIRouter(prefix="/v1", tags=["alerts"])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _changed(request: Request) -> None:
    hub = request.app.state.hub
    await hub.publish({"type": "alerts.changed"})


@router.get("/alerts", response_model=Page[AlertRead])
async def list_alerts(
    session: Session,
    state: Literal["active", "open", "acknowledged", "resolved", "all"] = "active",
    server_id: uuid.UUID | None = None,
    severity: Severity | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AlertRead]:
    return await service.list_alerts(
        session, state=state, server_id=server_id, severity=severity, limit=limit, offset=offset
    )


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertRead)
async def acknowledge_alert(
    alert_id: uuid.UUID, session: Session, request: Request, user: Operator
) -> AlertRead:
    alert = await service.acknowledge(session, alert_id, user.id)
    await audit.log(
        session,
        request,
        user,
        "alert.acknowledge",
        resource_type="alert",
        resource_id=alert_id,
        details={"title": alert.title},
    )
    await _changed(request)
    return AlertRead.model_validate(alert)


@router.post("/alerts/{alert_id}/resolve", response_model=AlertRead)
async def resolve_alert(
    alert_id: uuid.UUID, session: Session, request: Request, user: Operator
) -> AlertRead:
    alert = await service.resolve(session, alert_id, user.id)
    await audit.log(
        session,
        request,
        user,
        "alert.resolve",
        resource_type="alert",
        resource_id=alert_id,
        details={"title": alert.title},
    )
    await _changed(request)
    return AlertRead.model_validate(alert)


@router.get("/alert-rules", response_model=list[AlertRuleRead])
async def list_rules(session: Session) -> list[AlertRuleRead]:
    return await service.list_rules(session)


@router.post("/alert-rules", response_model=AlertRuleRead, status_code=status.HTTP_201_CREATED)
async def create_rule(
    body: AlertRuleCreate, session: Session, request: Request, user: Admin
) -> AlertRuleRead:
    rule = AlertRuleRead.model_validate(await service.create_rule(session, body, user.id))
    await audit.log(
        session,
        request,
        user,
        "rule.create",
        resource_type="alert_rule",
        resource_id=rule.id,
        details={"name": rule.name},
    )
    return rule


@router.patch("/alert-rules/{rule_id}", response_model=AlertRuleRead)
async def update_rule(
    rule_id: uuid.UUID, body: AlertRuleUpdate, session: Session, request: Request, user: Admin
) -> AlertRuleRead:
    rule = await service.update_rule(session, rule_id, body)
    await audit.log(
        session,
        request,
        user,
        "rule.update",
        resource_type="alert_rule",
        resource_id=rule_id,
        details=body.model_dump(mode="json", exclude_unset=True),
    )
    await _changed(request)
    return AlertRuleRead.model_validate(rule)


@router.delete("/alert-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule_id: uuid.UUID, session: Session, request: Request, user: Admin) -> None:
    await service.delete_rule(session, rule_id)
    await audit.log(
        session, request, user, "rule.delete", resource_type="alert_rule", resource_id=rule_id
    )
    await _changed(request)
