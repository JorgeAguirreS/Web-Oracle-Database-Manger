from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from .catalog import CatalogRepository
from .routes import BoundToken

router = APIRouter(prefix="/api/catalog")
Category = Literal[
    "views",
    "packages",
    "procedures",
    "functions",
    "sequences",
    "triggers",
    "indexes",
    "tablespaces",
    "users",
]
Name = Annotated[str, Query(min_length=1, max_length=128)]
repository = CatalogRepository()


@router.get("/{category}")
async def listing(
    category: Category,
    request: Request,
    token: BoundToken,
    scope: Literal["own", "accessible"] = "own",
    search: Annotated[str, Query(max_length=128)] = "",
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    async with request.app.state.sessions.use(token) as session:
        result = await repository.listing(
            session.connection, session.identity["schema"], category, scope, search, offset
        )
    return result


@router.get("/{category}/detail")
async def detail(
    category: Category,
    request: Request,
    token: BoundToken,
    name: Name,
    owner: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    source_offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    async with request.app.state.sessions.use(token) as session:
        result = await repository.detail(
            session.connection, session.identity["schema"], category, owner, name, source_offset
        )
    return result


@router.get("/views/preview")
async def view_preview(
    request: Request,
    token: BoundToken,
    name: Name,
    owner: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
):
    async with request.app.state.sessions.use(token) as session:
        result = await repository.view_preview(
            session.connection, session.identity["schema"], owner, name
        )
    return result
