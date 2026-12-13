"""Server-side sessions behind an HttpOnly cookie."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserSession

COOKIE_NAME = "sentinelops_session"
# Absolute lifetime and idle timeout: a stolen laptop's session dies after a quiet day.
SESSION_LIFETIME = timedelta(days=7)
IDLE_TIMEOUT = timedelta(hours=12)
# Writing last_seen_at on every request would turn every read into a write.
TOUCH_EVERY = timedelta(minutes=1)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(
    session: AsyncSession, user: User, *, ip: str | None, user_agent: str | None
) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    session.add(
        UserSession(
            token_hash=_hash(token),
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
            expires_at=now + SESSION_LIFETIME,
            ip=ip,
            user_agent=(user_agent or "")[:300] or None,
        )
    )
    return token


async def user_for_token(session: AsyncSession, token: str | None) -> User | None:
    """The active user behind a session cookie, or None (unknown, expired, idle, disabled)."""
    if not token or len(token) > 100:
        return None
    now = datetime.now(UTC)
    row = (
        await session.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.token_hash == _hash(token))
        )
    ).first()
    if row is None:
        return None
    user_session: UserSession = row[0]
    user: User = row[1]
    if (
        not user.is_active
        or user_session.expires_at <= now
        or user_session.last_seen_at <= now - IDLE_TIMEOUT
    ):
        return None
    if user_session.last_seen_at <= now - TOUCH_EVERY:
        await session.execute(
            update(UserSession)
            .where(UserSession.token_hash == user_session.token_hash)
            .values(last_seen_at=now)
        )
        await session.commit()
    return user


async def revoke_token(session: AsyncSession, token: str | None) -> None:
    if token:
        await session.execute(delete(UserSession).where(UserSession.token_hash == _hash(token)))


async def revoke_user_sessions(
    session: AsyncSession, user_id: object, *, keep_token: str | None = None
) -> None:
    statement = delete(UserSession).where(UserSession.user_id == user_id)
    if keep_token:
        statement = statement.where(UserSession.token_hash != _hash(keep_token))
    await session.execute(statement)
