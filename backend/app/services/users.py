"""Accounts: sign-in, users managed by admins, password changes."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import hash_password, needs_rehash, password_problem, verify_password
from app.auth.sessions import revoke_user_sessions
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import UserCreate, UserUpdate


class WeakPasswordError(AppError):
    status_code = 422
    code = "weak_password"


def _check_password(password: str, email: str) -> None:
    problem = password_problem(password, email=email)
    if problem:
        raise WeakPasswordError(problem)


async def find_by_email(session: AsyncSession, email: str) -> User | None:
    user: User | None = await session.scalar(
        select(User).where(func.lower(User.email) == email.strip().lower())
    )
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    """The user if the email and password match an active account; else None.

    Unknown email, wrong password and disabled account all look the same to the caller,
    and take the same time, so the endpoint does not reveal which accounts exist.
    """
    user = await find_by_email(session, email)
    ok = verify_password(user.password_hash if user else None, password)
    if not ok or user is None or not user.is_active:
        return None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = datetime.now(UTC)
    return user


async def create_user(session: AsyncSession, data: UserCreate) -> User:
    if await find_by_email(session, data.email):
        raise ConflictError("A user with this email already exists")
    _check_password(data.password, data.email)
    user = User(
        email=data.email.strip(),
        display_name=data.display_name.strip(),
        role=data.role,
        password_hash=hash_password(data.password),
    )
    session.add(user)
    await session.flush()
    return user


async def list_users(session: AsyncSession) -> list[User]:
    return list((await session.scalars(select(User).order_by(User.created_at))).all())


async def _active_admins(session: AsyncSession) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == UserRole.ADMIN, User.is_active)
        )
        or 0
    )


async def update_user(session: AsyncSession, user_id: uuid.UUID, data: UserUpdate) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    losing_admin = (
        user.role is UserRole.ADMIN
        and user.is_active
        and ((data.role is not None and data.role is not UserRole.ADMIN) or data.is_active is False)
    )
    if losing_admin and await _active_admins(session) <= 1:
        raise ConflictError("This is the last active admin. Make someone else admin first.")
    if data.display_name is not None:
        user.display_name = data.display_name.strip()
    if data.role is not None:
        user.role = data.role
    if data.password is not None:
        _check_password(data.password, user.email)
        user.password_hash = hash_password(data.password)
    if data.is_active is not None:
        user.is_active = data.is_active
    if data.is_active is False or data.password is not None or data.role is not None:
        # Changed access takes effect now, not when old sessions happen to expire.
        await revoke_user_sessions(session, user.id)
    return user


async def change_own_password(
    session: AsyncSession, user: User, current: str, new: str, keep_token: str | None
) -> None:
    if not verify_password(user.password_hash, current):
        raise WeakPasswordError("The current password is not correct.")
    _check_password(new, user.email)
    user.password_hash = hash_password(new)
    await revoke_user_sessions(session, user.id, keep_token=keep_token)


async def ensure_bootstrap_admin(session: AsyncSession, email: str, password: str) -> bool:
    """First start: create the admin from configuration if there are no users at all."""
    if await session.scalar(select(func.count()).select_from(User)):
        return False
    await create_user(
        session,
        UserCreate(
            email=email, display_name="Administrator", role=UserRole.ADMIN, password=password
        ),
    )
    await session.commit()
    return True
