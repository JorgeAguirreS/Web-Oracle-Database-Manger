import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict

from .browsing import BrowseInput, browse_table
from .errors import AppError
from .object_models import ObjectDefinition
from .objects import ObjectRepository
from .routes import BoundToken
from .sql import DDL_WARNING, SqlInput, execute_script, prepare

router = APIRouter(prefix="/api")
objects = ObjectRepository()


async def mutation_token(request: Request, token: BoundToken):
    session = request.app.state.sessions.get(token)
    if not secrets.compare_digest(
        session.csrf_token.encode(), request.headers.get("x-csrf-token", "").encode()
    ):
        raise AppError(
            403, "csrf_rejected", "The security token is invalid. Reload the page and try again."
        )
    return token


MutationToken = Annotated[str, Depends(mutation_token)]


@router.post("/tables/browse")
async def table_page(body: BrowseInput, request: Request, token: MutationToken):
    # Read-only POST keeps potentially sensitive filter values out of URLs/access logs.
    async with request.app.state.sessions.use(token) as session:
        result = await browse_table(session.connection, session.identity["schema"], body)
    return result


@router.post("/sql/prepare")
async def prepare_sql(body: SqlInput, request: Request, token: MutationToken):
    return prepare(body.sql)


@router.post("/sql/execute")
async def execute_sql(body: SqlInput, request: Request, token: MutationToken):
    async with request.app.state.sessions.use(token) as session:
        result = await execute_script(session.connection, body)
    return result


@router.get("/sql/transaction")
async def transaction_status(request: Request, token: BoundToken):
    async with request.app.state.sessions.use(token) as session:
        await session.connection.ping()
        result = {"transaction_pending": session.connection.transaction_in_progress}
    return result


class TransactionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["commit", "rollback"]
    confirmed: bool = False


@router.post("/sql/transaction")
async def transaction(body: TransactionInput, request: Request, token: MutationToken):
    if not body.confirmed:
        raise AppError(409, "confirmation_required", "Confirm the transaction action first.")
    async with request.app.state.sessions.use(token) as session:
        await getattr(session.connection, body.action)()
        result = {
            "transaction_pending": session.connection.transaction_in_progress,
            "action": body.action,
        }
    return result


@router.post("/objects/preview")
async def preview_object(body: ObjectDefinition, request: Request, token: MutationToken):
    return {"sql": body.sql() + ";", "warning": DDL_WARNING}


@router.post("/objects/create")
async def create_object(body: ObjectDefinition, request: Request, token: MutationToken):
    async with request.app.state.sessions.use(token) as session:
        result = await execute_script(
            session.connection, SqlInput(sql=body.sql(), confirmed=body.confirmed)
        )
    return result


@router.get("/objects")
async def list_objects(request: Request, token: BoundToken):
    async with request.app.state.sessions.use(token) as session:
        result = await objects.list_objects(session.connection)
    return result


@router.get("/objects/ddl")
async def object_ddl(
    request: Request,
    token: BoundToken,
    name: Annotated[str, Query(min_length=1, max_length=128)],
    kind: Literal[
        "TABLE",
        "VIEW",
        "PROCEDURE",
        "FUNCTION",
        "PACKAGE",
        "PACKAGE BODY",
        "INDEX",
        "SEQUENCE",
        "TRIGGER",
        "USER",
        "TABLESPACE",
    ],
):
    async with request.app.state.sessions.use(token) as session:
        result = await objects.ddl(session.connection, session.identity["schema"], name, kind)
    return result
