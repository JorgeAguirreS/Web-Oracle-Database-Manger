import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .auth_diagnostics import auth_stage, authentication_trace
from .errors import AppError

router = APIRouter(prefix="/api")


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=130)
    password: SecretStr = Field(min_length=1, max_length=1024)
    destination_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,40}$")

    @field_validator("username")
    @classmethod
    def validate_username(cls, value):
        value = value.strip()
        if not value or any(ord(char) < 32 for char in value) or "[" in value or "]" in value:
            raise ValueError("Enter an Oracle username without proxy syntax.")
        return value


async def session_token(request: Request):
    store = request.app.state.sessions
    token = request.cookies.get(request.app.state.settings.cookie_name)
    try:
        store.get(token)
    except AppError:
        await store.revoke(token)
        raise
    return token


Token = Annotated[str, Depends(session_token)]


async def bound_session_token(request: Request, token: Token):
    session = request.app.state.sessions.get(token)
    if not secrets.compare_digest(
        session.csrf_token.encode(), request.headers.get("x-session-token", "").encode()
    ):
        raise AppError(
            409,
            "session_changed",
            "The active Oracle session changed. Reload the workspace to continue.",
        )
    return token


BoundToken = Annotated[str, Depends(bound_session_token)]


def session_payload(session):
    return {
        "user": session.identity,
        "csrf_token": session.csrf_token,
        "connected": True,
        "transaction_pending": bool(getattr(session.connection, "transaction_in_progress", False)),
        "destination": session.destination.public() if session.destination else None,
        "profile": session.profile,
    }


@router.get("/health")
async def health():
    return {"status": "ok", "oracle": "not_checked"}


@router.get("/config")
async def public_config(request: Request):
    settings = request.app.state.settings
    return {
        "database_label": settings.approved_destinations[0].label,
        "service": settings.approved_destinations[0].service,
        "request_timeouts": settings.request_timeouts,
        "destinations": [d.public() for d in settings.approved_destinations],
    }


@router.post("/auth/login")
async def login(body: LoginInput, request: Request, response: Response):
    with authentication_trace(request.app.state.settings.auth_diagnostics):
        return await login_response(body, request, response)


async def login_response(body: LoginInput, request: Request, response: Response):
    state = request.app.state
    with auth_stage("login_limit_check"):
        state.limiter.check(request.client.host if request.client else "unknown")
    previous = request.cookies.get(state.settings.cookie_name)
    if previous:
        try:
            state.sessions.get(previous)
        except AppError:
            with auth_stage("previous_session_cleanup"):
                await state.sessions.revoke(previous)
        else:
            raise AppError(
                409,
                "already_connected",
                "A session is already active. Reload the page or log out first.",
            )
    destination = state.profiles.destination(body.destination_id)
    session = await state.sessions.login(
        body.username, body.password.get_secret_value(), destination
    )
    with auth_stage("login_response"):
        set_session_cookie(response, state.settings, session)
        return session_payload(session)


def set_session_cookie(response, settings, session):
    response.set_cookie(
        key=settings.cookie_name,
        value=session.token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        max_age=settings.session_max_seconds,
    )


@router.get("/auth/me")
async def me(request: Request, token: Token):
    async with request.app.state.sessions.use(token) as session:
        await session.connection.ping()
        result = session_payload(session)
    return result


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    state = request.app.state
    token = request.cookies.get(state.settings.cookie_name)
    try:
        session = state.sessions.get(token)
    except AppError:
        session = None
    if session and not secrets.compare_digest(
        session.csrf_token.encode(), request.headers.get("x-csrf-token", "").encode()
    ):
        raise AppError(
            403, "csrf_rejected", "The security token is invalid. Reload the page and try again."
        )
    await state.sessions.revoke(token)
    # A late logout for a replaced token must not clear a newer connection's cookie.
    if session is not None:
        response.delete_cookie(
            state.settings.cookie_name,
            path="/",
            secure=state.settings.cookie_secure,
            httponly=True,
            samesite="strict",
        )
    return {"logged_out": True}


@router.get("/tables")
async def tables(request: Request, token: BoundToken):
    async with request.app.state.sessions.use(token) as session:
        result = await request.app.state.tables.list_tables(session.connection)
    return result


@router.get("/tables/detail")
async def table_detail(
    request: Request, token: BoundToken, name: Annotated[str, Query(min_length=1, max_length=128)]
):
    async with request.app.state.sessions.use(token) as session:
        result = await request.app.state.tables.inspect(
            session.connection, session.identity["schema"], name
        )
    return result
