"""Sign-in, sign-out, the current user; user management and the audit trail (admins)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings
from app.auth.deps import Admin, CurrentUser
from app.auth.sessions import COOKIE_NAME, SESSION_LIFETIME, create_session, revoke_token
from app.core.config import Settings
from app.core.exceptions import RateLimitedError, UnauthorizedError
from app.core.ratelimit import KeyedBuckets
from app.db.session import get_session
from app.models.audit import AuditLog
from app.schemas.auth import (
    AuditEntry,
    LoginRequest,
    PasswordChange,
    UserCreate,
    UserRead,
    UserUpdate,
)
from app.schemas.common import Page
from app.services import audit, users

router = APIRouter(prefix="/v1", tags=["auth"])
Session = Annotated[AsyncSession, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


class LoginLimits:
    """Failed sign-ins: per address (a guesser) and per account (a targeted guess).

    An account that hits its limit is not disabled - that would let anyone lock the
    admin out - its sign-ins just wait until the window refills.
    """

    def __init__(self) -> None:
        self.per_ip = KeyedBuckets(20, 15 * 60)
        self.per_account = KeyedBuckets(5, 15 * 60)


def _limits(request: Request) -> LoginLimits:
    limits: LoginLimits = request.app.state.login_limits
    return limits


def _set_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,  # not readable from JavaScript: an XSS cannot steal it
        secure=settings.session_cookie_secure,  # HTTPS only (off for local http)
        samesite="strict",  # never sent on cross-site requests: CSRF protection
        path="/api",
    )


@router.post("/auth/login", response_model=UserRead)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: Session,
    settings: AppSettings,
) -> UserRead:
    limits = _limits(request)
    ip = request.client.host if request.client else "unknown"
    account = body.email.strip().lower()
    wait = max(limits.per_ip.blocked_for(ip), limits.per_account.blocked_for(account))
    if wait:
        raise RateLimitedError("Too many failed sign-ins. Try again later.", retry_after=wait)

    user = await users.authenticate(session, body.email, body.password)
    if user is None:
        limits.per_ip.take(ip)
        limits.per_account.take(account)
        audit.record(session, request, None, "auth.login", success=False, actor_label=account[:320])
        await session.commit()
        raise UnauthorizedError("Email or password is not correct")

    token = await create_session(session, user, ip=ip, user_agent=request.headers.get("user-agent"))
    audit.record(session, request, user, "auth.login")
    await session.commit()
    _set_cookie(response, token, settings)
    return UserRead.model_validate(user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, session: Session, user: CurrentUser) -> None:
    await revoke_token(session, request.cookies.get(COOKIE_NAME))
    audit.record(session, request, user, "auth.logout")
    await session.commit()
    response.delete_cookie(COOKIE_NAME, path="/api")


@router.get("/auth/me", response_model=UserRead)
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.post("/auth/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange, request: Request, session: Session, user: CurrentUser
) -> None:
    """Change your own password; your other sessions are signed out."""
    await users.change_own_password(
        session, user, body.current_password, body.new_password, request.cookies.get(COOKIE_NAME)
    )
    audit.record(
        session, request, user, "auth.password_change", resource_type="user", resource_id=user.id
    )
    await session.commit()


# ---------------------------------------------------------------- users (admin)


@router.get("/users", response_model=list[UserRead])
async def list_users(session: Session, _: Admin) -> list[UserRead]:
    return [UserRead.model_validate(u) for u in await users.list_users(session)]


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate, request: Request, session: Session, admin: Admin
) -> UserRead:
    user = await users.create_user(session, body)
    audit.record(
        session,
        request,
        admin,
        "user.create",
        resource_type="user",
        resource_id=user.id,
        details={"email": user.email, "role": user.role},
    )
    await session.commit()
    return UserRead.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, request: Request, session: Session, admin: Admin
) -> UserRead:
    user = await users.update_user(session, user_id, body)
    changes = body.model_dump(mode="json", exclude_unset=True)
    if "password" in changes:
        changes["password"] = "(reset)"  # noqa: S105 - a marker; never log a password
    audit.record(
        session,
        request,
        admin,
        "user.update",
        resource_type="user",
        resource_id=user_id,
        details=changes,
    )
    await session.commit()
    return UserRead.model_validate(user)


# ---------------------------------------------------------------- audit trail (admin)


@router.get("/audit", response_model=Page[AuditEntry])
async def audit_trail(
    session: Session,
    _: Admin,
    action: Annotated[str | None, Query(max_length=100, description="prefix, e.g. 'auth.'")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AuditEntry]:
    conditions = [AuditLog.action.startswith(action)] if action else []
    total = await session.scalar(select(func.count()).select_from(AuditLog).where(*conditions))
    rows = await session.scalars(
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return Page(
        items=[AuditEntry.model_validate(r) for r in rows.all()],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )
