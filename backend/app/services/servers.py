import uuid
from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.models.server import Server, ServerGroup
from app.repositories.servers import ServerFilters, ServerGroupRepository, ServerRepository
from app.schemas.servers import (
    AgentSummary,
    ServerCreate,
    ServerGroupCreate,
    ServerGroupRead,
    ServerGroupSummary,
    ServerGroupUpdate,
    ServerRead,
    ServerUpdate,
)

# Unique constraint name -> message. Relying on the database (not a SELECT before the
# INSERT) is the only race-free way to guarantee uniqueness.
_UNIQUE_MESSAGES = {
    "uq_servers_name": "A server with this name already exists",
    "uq_server_groups_name": "A group with this name already exists",
}


def _conflict_from(exc: IntegrityError) -> ConflictError | None:
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint is None:  # asyncpg exposes it differently
        constraint = getattr(exc.orig, "constraint_name", None) or getattr(
            getattr(exc.orig, "__cause__", None), "constraint_name", None
        )
    message = _UNIQUE_MESSAGES.get(constraint or "")
    return ConflictError(message) if message else None


def to_server_read(server: Server) -> ServerRead:
    active_agent = next((a for a in server.agents if a.revoked_at is None), None)
    return ServerRead(
        id=server.id,
        name=server.name,
        description=server.description,
        group=ServerGroupSummary.model_validate(server.group) if server.group else None,
        environment=server.environment,
        labels=server.labels,
        status=server.status,
        recovery_enabled=server.recovery_enabled,
        agent=AgentSummary.model_validate(active_agent) if active_agent else None,
        created_at=server.created_at,
        updated_at=server.updated_at,
    )


def to_group_read(group: ServerGroup, server_count: int) -> ServerGroupRead:
    return ServerGroupRead(
        id=group.id,
        name=group.name,
        description=group.description,
        min_healthy_servers=group.min_healthy_servers,
        server_count=server_count,
        created_at=group.created_at,
        updated_at=group.updated_at,
    )


class ServerGroupService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._groups = ServerGroupRepository(session)

    async def list(self) -> list[ServerGroupRead]:
        return [to_group_read(group, count) for group, count in await self._groups.list()]

    async def get(self, group_id: uuid.UUID) -> ServerGroupRead:
        row = await self._groups.get_with_count(group_id)
        if row is None:
            raise NotFoundError("Server group not found")
        return to_group_read(*row)

    async def create(self, data: ServerGroupCreate) -> ServerGroupRead:
        group = ServerGroup(**data.model_dump())
        self._groups.add(group)
        await self._commit()
        return await self.get(group.id)

    async def update(self, group_id: uuid.UUID, data: ServerGroupUpdate) -> ServerGroupRead:
        group = await self._groups.get(group_id)
        if group is None:
            raise NotFoundError("Server group not found")
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(group, key, value)
        await self._commit()
        await self._session.refresh(group)
        return await self.get(group_id)

    async def delete(self, group_id: uuid.UUID) -> None:
        """Servers in the group are kept; they just become ungrouped (ON DELETE SET NULL)."""
        group = await self._groups.get(group_id)
        if group is None:
            raise NotFoundError("Server group not found")
        await self._groups.delete(group)
        await self._commit()

    async def _commit(self) -> None:
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise _conflict_from(exc) or exc from exc


class ServerService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._servers = ServerRepository(session)
        self._groups = ServerGroupRepository(session)

    async def list(
        self, filters: ServerFilters, *, limit: int, offset: int
    ) -> tuple[list[ServerRead], int]:
        servers, total = await self._servers.list(filters, limit=limit, offset=offset)
        return [to_server_read(s) for s in servers], total

    async def get(self, server_id: uuid.UUID) -> ServerRead:
        return to_server_read(await self._get(server_id))

    async def create(self, data: ServerCreate) -> ServerRead:
        await self._ensure_group(data.group_id)
        server = Server(**data.model_dump())
        self._servers.add(server)
        await self._commit()
        return await self.get(server.id)

    async def update(self, server_id: uuid.UUID, data: ServerUpdate) -> ServerRead:
        server = await self._get(server_id)
        changes = data.model_dump(exclude_unset=True)
        if "group_id" in changes:
            await self._ensure_group(changes["group_id"])
        for key, value in changes.items():
            setattr(server, key, value)
        await self._commit()
        self._session.expire_all()
        return await self.get(server_id)

    async def delete(self, server_id: uuid.UUID) -> None:
        """Deletes the server and, by cascade, its agents, metrics, logs and alerts."""
        server = await self._get(server_id)
        await self._servers.delete(server)
        await self._commit()

    async def _get(self, server_id: uuid.UUID) -> Server:
        server = await self._servers.get(server_id)
        if server is None:
            raise NotFoundError("Server not found")
        return server

    async def _ensure_group(self, group_id: uuid.UUID | None) -> None:
        if group_id is not None and await self._groups.get(group_id) is None:
            raise NotFoundError("Server group not found")

    async def _commit(self) -> None:
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise _conflict_from(exc) or exc from exc


def labels_from_query(values: Sequence[str]) -> dict[str, str]:
    """`?label=role=web&label=region=il` -> {"role": "web", "region": "il"}."""
    labels: dict[str, str] = {}
    for item in values:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"label filter must look like key=value, got {item!r}")
        labels[key] = value
    return labels
