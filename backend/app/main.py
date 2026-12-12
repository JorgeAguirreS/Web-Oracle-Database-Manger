import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .auth_diagnostics import log_runtime
from .catalog_routes import router as catalog_router
from .config import Settings
from .errors import AppError
from .oracle import OracleGateway
from .profile_routes import router as profile_router
from .profiles import ProfileStore
from .routes import router
from .runtime import require_compatible_event_loop
from .security import SecurityMiddleware
from .sessions import LoginLimiter, SessionStore
from .sql_routes import router as sql_router
from .tables import TableRepository


def create_app(settings=None, gateway=None):
    settings = settings or Settings.from_env()
    store = SessionStore(settings, gateway or OracleGateway(settings))

    @asynccontextmanager
    async def lifespan(app):
        if gateway is None:
            require_compatible_event_loop()
        if settings.auth_diagnostics:
            log_runtime(settings)
        sweeper = asyncio.create_task(store.sweep())
        try:
            yield
        finally:
            sweeper.cancel()
            with suppress(asyncio.CancelledError):
                await sweeper
            await store.close_all()

    app = FastAPI(
        title="Oracle Database Manager API",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.sessions = store
    app.state.limiter = LoginLimiter(settings)
    app.state.tables = TableRepository()
    app.state.profiles = ProfileStore(settings)
    app.add_middleware(SecurityMiddleware, settings=settings)

    @app.exception_handler(AppError)
    async def application_error(request: Request, exc: AppError):
        response = JSONResponse({"error": {"code": exc.code, "message": exc.message}}, exc.status)
        # A late failed GET must not clear a cookie just issued to another browser tab.
        # Explicit logout clears it; a new login replaces an expired session ID.
        if exc.status == 429:
            response.headers["Retry-After"] = str(settings.login_window_seconds)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # FastAPI's default response includes the rejected input, potentially a password.
        return JSONResponse(
            {
                "error": {
                    "code": "invalid_input",
                    "message": "Check the required fields and their lengths.",
                }
            },
            422,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(
            {
                "error": {
                    "code": "http_error",
                    "message": "The requested endpoint or method is unavailable.",
                }
            },
            exc.status_code,
        )

    app.include_router(router)
    app.include_router(sql_router)
    app.include_router(profile_router)
    app.include_router(catalog_router)
    return app


app = create_app()
