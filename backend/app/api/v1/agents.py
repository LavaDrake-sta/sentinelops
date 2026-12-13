"""Issuing agent credentials (admin). Tokens appear in a response exactly once."""

import shlex
import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings
from app.auth.deps import Admin
from app.core.config import Settings
from app.db.session import get_session
from app.models.enums import Environment
from app.models.server import EnrollmentToken
from app.schemas.common import ORMModel
from app.schemas.servers import Labels
from app.services.agents import create_join_token, issue_agent_token, revoke_join_token

router = APIRouter(prefix="/v1", tags=["agents"])

Session = Annotated[AsyncSession, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


def public_api_url(request: Request, settings: Settings) -> str:
    return (settings.public_api_url or str(request.base_url)).rstrip("/")


def install_command(api_url: str, flag: str, token: str) -> str:
    return (
        f"curl -fsSL {shlex.quote(api_url + '/api/install.sh')} | sudo bash -s -- "
        f"--api-url {shlex.quote(api_url)} {flag} {shlex.quote(token)}"
    )


class AgentTokenResponse(BaseModel):
    token: str = Field(
        description="Shown once. Store it on the server; it cannot be retrieved later."
    )
    token_prefix: str
    install_command: str


@router.post(
    "/servers/{server_id}/agent-token",
    response_model=AgentTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_agent_token(
    server_id: uuid.UUID, request: Request, session: Session, settings: AppSettings, user: Admin
) -> AgentTokenResponse:
    """Issue a token for this server. Any previous token stops working immediately."""
    issued = await issue_agent_token(session, server_id, user)
    return AgentTokenResponse(
        token=issued.token,
        token_prefix=issued.token_prefix,
        install_command=install_command(public_api_url(request, settings), "--token", issued.token),
    )


# ---------------------------------------------------------------- join tokens


class JoinTokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: uuid.UUID | None = None
    environment: Environment = Environment.PRODUCTION
    labels: Labels = Field(default_factory=dict)
    expires_in_hours: int = Field(default=24, ge=1, le=24 * 30)
    max_uses: int | None = Field(default=10, ge=1, le=10_000)
    description: str | None = Field(default=None, max_length=500)


class JoinTokenRead(ORMModel):
    id: uuid.UUID
    token_prefix: str
    description: str | None
    group_id: uuid.UUID | None
    environment: Environment
    labels: dict[str, str]
    expires_at: datetime
    max_uses: int | None
    use_count: int
    revoked_at: datetime | None
    created_at: datetime


class JoinTokenCreated(JoinTokenRead):
    token: str
    install_command: str


@router.get("/enrollment-tokens", response_model=list[JoinTokenRead])
async def list_join_tokens(session: Session) -> list[EnrollmentToken]:
    result = await session.scalars(
        select(EnrollmentToken).order_by(EnrollmentToken.created_at.desc())
    )
    return list(result.all())


@router.post(
    "/enrollment-tokens", response_model=JoinTokenCreated, status_code=status.HTTP_201_CREATED
)
async def create_enrollment_token(
    body: JoinTokenCreate, request: Request, session: Session, settings: AppSettings, user: Admin
) -> JoinTokenCreated:
    created = await create_join_token(
        session,
        group_id=body.group_id,
        environment=body.environment,
        labels=body.labels,
        expires_in=timedelta(hours=body.expires_in_hours),
        max_uses=body.max_uses,
        description=body.description,
        actor=user,
    )
    record = JoinTokenRead.model_validate(created.record)
    return JoinTokenCreated(
        **record.model_dump(),
        token=created.token,
        install_command=install_command(
            public_api_url(request, settings), "--join-token", created.token
        ),
    )


@router.delete("/enrollment-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_enrollment_token(
    token_id: uuid.UUID, session: Session, request: Request, user: Admin
) -> None:
    await revoke_join_token(session, token_id, user)
