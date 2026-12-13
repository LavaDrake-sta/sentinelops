"""Administration from the command line, e.g. inside the container:

    docker compose exec backend python -m app.cli create-user --email adi@example.com --role admin

The password is read from the terminal (never from the command line, where it would
end up in shell history and in `ps` output), or from SENTINELOPS_PASSWORD for scripts.
"""

import argparse
import asyncio
import getpass
import os
import sys

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.db.session import create_engine, create_sessionmaker
from app.models.enums import UserRole
from app.schemas.auth import UserCreate, UserUpdate
from app.services import users


async def _create_user(email: str, name: str, role: UserRole, password: str) -> int:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            user = await users.create_user(
                session, UserCreate(email=email, display_name=name, role=role, password=password)
            )
            await session.commit()
            print(f"Created {user.role.value} {user.email}")
            return 0
    except AppError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


async def _reset_password(email: str, password: str) -> int:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            user = await users.find_by_email(session, email)
            if user is None:
                print(f"error: no user {email}", file=sys.stderr)
                return 1
            await users.update_user(session, user.id, UserUpdate(password=password))
            await session.commit()
            print(f"Password reset for {user.email}; their sessions were signed out")
            return 0
    except AppError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


def _password() -> str:
    from_env = os.environ.get("SENTINELOPS_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password (12+ characters): ")
    if getpass.getpass("Repeat: ") != first:
        sys.exit("error: the passwords do not match")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-user", help="add a user")
    create.add_argument("--email", required=True)
    create.add_argument("--name", default="Administrator")
    create.add_argument("--role", choices=[r.value for r in UserRole], default="viewer")
    reset = sub.add_parser("reset-password", help="set a new password for a user")
    reset.add_argument("--email", required=True)
    args = parser.parse_args(argv)

    if args.command == "create-user":
        return asyncio.run(_create_user(args.email, args.name, UserRole(args.role), _password()))
    return asyncio.run(_reset_password(args.email, _password()))


if __name__ == "__main__":
    sys.exit(main())
