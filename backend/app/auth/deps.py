"""FastAPI dependencies: who is calling, and may they do this?

Roles are ordered: viewer < operator < admin. Every /api/v1 route needs at least a
viewer; routes that change something ask for more (see `require`).
"""

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.sessions import COOKIE_NAME, user_for_token
from app.core.exceptions import AppError, UnauthorizedError
from app.db.session import get_session
from app.models.enums import UserRole
from app.models.user import User

RANK = {UserRole.VIEWER: 0, UserRole.OPERATOR: 1, UserRole.ADMIN: 2}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Browsers send this only for same-origin scripts (a custom header forces a CORS
# preflight, which we do not allow for other origins): a second CSRF guard next to the
# SameSite=Strict cookie.
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "SentinelOps"


@dataclass(frozen=True, slots=True)
class Actor:
    """Who is calling, as plain values: usable after the ORM object has expired."""

    id: uuid.UUID
    email: str
    role: UserRole


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class SignInRequiredError(UnauthorizedError):
    code = "sign_in_required"


async def current_user(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> User:
    user = await user_for_token(session, request.cookies.get(COOKIE_NAME))
    if user is None:
        raise SignInRequiredError("Sign in to continue")
    if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise ForbiddenError(f"Missing the {CSRF_HEADER} header")
    request.state.actor = Actor(user.id, user.email, user.role)
    return user


def require(role: UserRole):  # type: ignore[no-untyped-def]
    """Dependency: the signed-in user has at least `role`."""

    async def check(user: Annotated[User, Depends(current_user)]) -> User:
        if RANK[user.role] < RANK[role]:
            raise ForbiddenError(f"This needs the {role.value} role (you are {user.role.value})")
        return user

    return check


CurrentUser = Annotated[User, Depends(current_user)]
Operator = Annotated[User, Depends(require(UserRole.OPERATOR))]
Admin = Annotated[User, Depends(require(UserRole.ADMIN))]


async def websocket_user(websocket: WebSocket, session: AsyncSession) -> User | None:
    """The browser sends the session cookie with the WebSocket handshake (same origin)."""
    return await user_for_token(session, websocket.cookies.get(COOKIE_NAME))
