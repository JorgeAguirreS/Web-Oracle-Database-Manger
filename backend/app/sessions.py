import asyncio
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import oracledb

from .auth_diagnostics import auth_stage
from .errors import AppError, oracle_error, session_error
from .oracle import close_connection


@dataclass
class Session:
    token: str
    csrf_token: str
    connection: object
    identity: dict
    created: float
    touched: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    active: bool = True
    closed: bool = False

    async def close(self):
        # Caller holds lock. Logout and an in-flight request may both request cleanup.
        if not self.closed:
            self.closed = True
            await close_connection(self.connection)


class LoginLimiter:
    """Bounded, in-memory IP and global sliding windows; never trust forwarded IP headers."""

    def __init__(self, settings, clock=time.monotonic):
        self.settings = settings
        self.clock = clock
        self.attempts = deque()

    def check(self, address):
        now = self.clock()
        while self.attempts and self.attempts[0][0] <= now - self.settings.login_window_seconds:
            self.attempts.popleft()
        if (
            len(self.attempts) >= self.settings.login_global_attempts
            or sum(ip == address for _, ip in self.attempts) >= self.settings.login_attempts
        ):
            raise AppError(
                429, "login_rate_limit", "Too many connection attempts. Please try again later."
            )
        self.attempts.append((now, address))


class SessionStore:
    """One process/event loop only. Each session owns one serialized Oracle connection."""

    def __init__(self, settings, gateway, clock=time.monotonic):
        self.settings = settings
        self.gateway = gateway
        self.clock = clock
        self.sessions = {}
        self.pending_logins = 0

    def expired(self, session):
        now = self.clock()
        return (
            now - session.touched >= self.settings.session_idle_seconds
            or now - session.created >= self.settings.session_max_seconds
        )

    def get(self, token):
        session = self.sessions.get(token)
        if session is None or not session.active or self.expired(session):
            raise session_error()
        return session

    async def login(self, username, password):
        with auth_stage("expired_session_cleanup"):
            await self.cleanup()
        if (
            len(self.sessions) + self.pending_logins >= self.settings.max_sessions
            or self.pending_logins >= self.settings.max_login_concurrency
        ):
            raise AppError(
                503,
                "session_capacity",
                "Connection capacity is currently full. Please try again later.",
            )
        self.pending_logins += 1
        try:
            connection, identity = await self.gateway.connect(username, password)
            now = self.clock()
            with auth_stage("session_register"):
                session = Session(
                    secrets.token_urlsafe(32),
                    secrets.token_urlsafe(32),
                    connection,
                    identity,
                    now,
                    now,
                )
                self.sessions[session.token] = session
            return session
        finally:
            self.pending_logins -= 1

    async def revoke(self, token):
        session = self.sessions.pop(token, None)
        if session is not None:
            # Invalidate before waiting: a running request must not publish results after logout.
            session.active = False
            async with session.lock:
                await session.close()

    @asynccontextmanager
    async def use(self, token):
        session = self.get(token)
        try:
            await asyncio.wait_for(session.lock.acquire(), self.settings.query_timeout_seconds)
        except TimeoutError:
            raise AppError(
                409, "session_busy", "Another request is still running. Try again shortly."
            ) from None
        close = False
        try:
            if not session.active or self.expired(session):
                close = True
                raise session_error()
            session.touched = self.clock()
            async with asyncio.timeout(self.settings.query_timeout_seconds):
                yield session
            if not session.active or self.expired(session):
                close = True
                raise session_error()
            session.touched = self.clock()
        except oracledb.Error as exc:
            error = oracle_error(exc)
            close = error.status in {401, 502, 504}
            raise error from None
        except TimeoutError:
            close = True
            raise AppError(
                504, "query_timeout", "The database operation timed out. Please connect again."
            ) from None
        except asyncio.CancelledError:
            close = True
            raise
        except AppError:
            raise
        except Exception:
            close = True
            raise
        finally:
            try:
                if close:
                    self.sessions.pop(token, None)
                    session.active = False
                    await session.close()
            finally:
                session.lock.release()

    async def cleanup(self):
        tokens = [token for token, session in self.sessions.items() if self.expired(session)]
        await asyncio.gather(*(self.revoke(token) for token in tokens))

    async def close_all(self):
        await asyncio.gather(*(self.revoke(token) for token in list(self.sessions)))

    async def sweep(self):
        while True:
            await asyncio.sleep(self.settings.session_sweep_seconds)
            await self.cleanup()
