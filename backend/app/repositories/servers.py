import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload

from app.models.enums import Environment, ServerStatus
from app.models.server import Agent, Server, ServerGroup


@dataclass(frozen=True)
class ServerFilters:
    group_id: uuid.UUID | None = None
    environment: Environment | None = None
    status: ServerStatus | None = None
    labels: dict[str, str] = field(default_factory=dict)
    search: str | None = None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ServerGroupRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _with_counts(self) -> Select[tuple[ServerGroup, int]]:
        count = (
            select(func.count(Server.id))
            .where(Server.group_id == ServerGroup.id)
            .correlate(ServerGroup)
            .scalar_subquery()
        )
        return select(ServerGroup, count.label("server_count"))

    async def list(self) -> Sequence[tuple[ServerGroup, int]]:
        result = await self._session.execute(self._with_counts().order_by(ServerGroup.name))
        return [(group, count) for group, count in result.all()]

    async def get(self, group_id: uuid.UUID) -> ServerGroup | None:
        return await self._session.get(ServerGroup, group_id)

    async def get_with_count(self, group_id: uuid.UUID) -> tuple[ServerGroup, int] | None:
        result = await self._session.execute(self._with_counts().where(ServerGroup.id == group_id))
        row = result.one_or_none()
        return (row[0], row[1]) if row else None

    def add(self, group: ServerGroup) -> None:
        self._session.add(group)

    async def delete(self, group: ServerGroup) -> None:
        await self._session.delete(group)


class ServerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _base(self) -> Select[tuple[Server]]:
        # Eager-load what ServerRead needs, so serialization never triggers lazy loads
        # (which are not allowed with async sessions).
        return (
            select(Server)
            .outerjoin(Agent, (Agent.server_id == Server.id) & Agent.revoked_at.is_(None))
            .options(contains_eager(Server.agents), selectinload(Server.group))
        )

    def _filtered(self, filters: ServerFilters) -> Select[tuple[Server]]:
        stmt = self._base()
        if filters.group_id is not None:
            stmt = stmt.where(Server.group_id == filters.group_id)
        if filters.environment is not None:
            stmt = stmt.where(Server.environment == filters.environment)
        if filters.status is not None:
            stmt = stmt.where(Server.status == filters.status)
        if filters.labels:
            stmt = stmt.where(Server.labels.contains(filters.labels))  # uses the GIN index
        if filters.search:
            stmt = stmt.where(Server.name.ilike(f"%{_escape_like(filters.search)}%", escape="\\"))
        return stmt

    async def list(
        self, filters: ServerFilters, *, limit: int, offset: int
    ) -> tuple[Sequence[Server], int]:
        stmt = self._filtered(filters)
        total = await self._session.scalar(
            select(func.count()).select_from(stmt.with_only_columns(Server.id).subquery())
        )
        result = await self._session.execute(stmt.order_by(Server.name).limit(limit).offset(offset))
        return result.unique().scalars().all(), int(total or 0)

    async def get(self, server_id: uuid.UUID) -> Server | None:
        result = await self._session.execute(self._base().where(Server.id == server_id))
        return result.unique().scalar_one_or_none()

    def add(self, server: Server) -> None:
        self._session.add(server)

    async def delete(self, server: Server) -> None:
        await self._session.delete(server)
