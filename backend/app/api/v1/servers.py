"""Server and server-group management. Reading needs a viewer, changing needs an admin."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Admin
from app.core.exceptions import AppError
from app.db.session import get_session
from app.models.enums import Environment, ServerStatus
from app.repositories.servers import ServerFilters
from app.schemas.common import Page
from app.schemas.servers import (
    ServerCreate,
    ServerGroupCreate,
    ServerGroupRead,
    ServerGroupUpdate,
    ServerRead,
    ServerUpdate,
)
from app.services import audit
from app.services.servers import ServerGroupService, ServerService, labels_from_query

router = APIRouter(prefix="/v1", tags=["servers"])

Session = Annotated[AsyncSession, Depends(get_session)]


async def fleet_changed(request: Request) -> None:
    await request.app.state.hub.publish({"type": "fleet.changed"})


class InvalidFilterError(AppError):
    status_code = 422
    code = "validation_error"


# ---------------------------------------------------------------- groups


@router.get("/server-groups", response_model=list[ServerGroupRead])
async def list_groups(session: Session) -> list[ServerGroupRead]:
    return await ServerGroupService(session).list()


@router.post("/server-groups", response_model=ServerGroupRead, status_code=status.HTTP_201_CREATED)
async def create_group(
    data: ServerGroupCreate, session: Session, request: Request, user: Admin
) -> ServerGroupRead:
    group = await ServerGroupService(session).create(data)
    await audit.log(
        session,
        request,
        user,
        "group.create",
        resource_type="group",
        resource_id=group.id,
        details={"name": group.name},
    )
    await fleet_changed(request)
    return group


@router.get("/server-groups/{group_id}", response_model=ServerGroupRead)
async def get_group(group_id: uuid.UUID, session: Session) -> ServerGroupRead:
    return await ServerGroupService(session).get(group_id)


@router.patch("/server-groups/{group_id}", response_model=ServerGroupRead)
async def update_group(
    group_id: uuid.UUID, data: ServerGroupUpdate, session: Session, request: Request, user: Admin
) -> ServerGroupRead:
    group = await ServerGroupService(session).update(group_id, data)
    await audit.log(
        session,
        request,
        user,
        "group.update",
        resource_type="group",
        resource_id=group_id,
        details=data.model_dump(mode="json", exclude_unset=True),
    )
    return group


@router.delete("/server-groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: uuid.UUID, session: Session, request: Request, user: Admin
) -> None:
    await ServerGroupService(session).delete(group_id)
    await audit.log(
        session, request, user, "group.delete", resource_type="group", resource_id=group_id
    )
    await fleet_changed(request)


# ---------------------------------------------------------------- servers


@router.get("/servers", response_model=Page[ServerRead])
async def list_servers(
    session: Session,
    group_id: uuid.UUID | None = None,
    environment: Environment | None = None,
    status_: Annotated[ServerStatus | None, Query(alias="status")] = None,
    label: Annotated[list[str], Query(description="key=value, repeatable")] = [],  # noqa: B006
    q: Annotated[str | None, Query(max_length=100, description="name contains")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ServerRead]:
    try:
        labels = labels_from_query(label)
    except ValueError as exc:
        raise InvalidFilterError(str(exc)) from exc
    filters = ServerFilters(
        group_id=group_id, environment=environment, status=status_, labels=labels, search=q
    )
    items, total = await ServerService(session).list(filters, limit=limit, offset=offset)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("/servers", response_model=ServerRead, status_code=status.HTTP_201_CREATED)
async def create_server(
    data: ServerCreate, session: Session, request: Request, user: Admin
) -> ServerRead:
    server = await ServerService(session).create(data)
    await audit.log(
        session,
        request,
        user,
        "server.create",
        resource_type="server",
        resource_id=server.id,
        details={"name": server.name},
    )
    await fleet_changed(request)
    return server


@router.get("/servers/{server_id}", response_model=ServerRead)
async def get_server(server_id: uuid.UUID, session: Session) -> ServerRead:
    return await ServerService(session).get(server_id)


@router.patch("/servers/{server_id}", response_model=ServerRead)
async def update_server(
    server_id: uuid.UUID, data: ServerUpdate, session: Session, request: Request, user: Admin
) -> ServerRead:
    server = await ServerService(session).update(server_id, data)
    await audit.log(
        session,
        request,
        user,
        "server.update",
        resource_type="server",
        resource_id=server_id,
        details=data.model_dump(mode="json", exclude_unset=True),
    )
    await fleet_changed(request)
    return server


@router.delete("/servers/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server(
    server_id: uuid.UUID, session: Session, request: Request, user: Admin
) -> None:
    await ServerService(session).delete(server_id)
    await audit.log(
        session, request, user, "server.delete", resource_type="server", resource_id=server_id
    )
    await fleet_changed(request)
