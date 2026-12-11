import asyncio
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.errors import AppError
from app.sessions import LoginLimiter, SessionStore


async def test_sessions_are_isolated_and_cleanup_expiry(gateway):
    clock = [100.0]
    store = SessionStore(Settings(), gateway, clock=lambda: clock[0])
    first = await store.login("one", "password")
    second = await store.login("two", "password")
    assert first.connection is not second.connection
    assert first.csrf_token != second.csrf_token
    await store.revoke(first.token)
    assert store.get(second.token).identity["username"] == "TWO"
    clock[0] += 1801
    await store.cleanup()
    assert not store.sessions
    second.connection.close.assert_awaited_once()


async def test_absolute_expiry_despite_recent_activity(gateway):
    clock = [0]
    store = SessionStore(Settings(session_max_seconds=10), gateway, clock=lambda: clock[0])
    session = await store.login("student", "password")
    clock[0] = 11
    session.touched = 10
    with pytest.raises(AppError, match="session has ended"):
        store.get(session.token)
    await store.cleanup()
    session.connection.close.assert_awaited_once()


async def test_same_connection_is_serialized(gateway):
    store = SessionStore(Settings(), gateway)
    session = await store.login("student", "password")
    entered = asyncio.Event()
    release = asyncio.Event()
    order = []

    async def first():
        async with store.use(session.token):
            order.append(1)
            entered.set()
            await release.wait()
            order.append(2)

    async def second():
        async with store.use(session.token):
            order.append(3)

    one = asyncio.create_task(first())
    await entered.wait()
    two = asyncio.create_task(second())
    await asyncio.sleep(0)
    assert order == [1]
    release.set()
    await asyncio.gather(one, two)
    assert order == [1, 2, 3]
    await store.close_all()


async def test_logout_discards_in_flight_result(gateway):
    store = SessionStore(Settings(), gateway)
    session = await store.login("student", "password")
    entered = asyncio.Event()
    release = asyncio.Event()

    async def query():
        async with store.use(session.token):
            entered.set()
            await release.wait()
            result = "private data"
        return result

    task = asyncio.create_task(query())
    await entered.wait()
    logout = asyncio.create_task(store.revoke(session.token))
    await asyncio.sleep(0)
    assert not session.active
    release.set()
    with pytest.raises(AppError) as exc:
        await task
    assert exc.value.status == 401
    await logout
    assert not store.sessions
    session.connection.close.assert_awaited_once()


async def test_timeout_invalidates_connection(gateway):
    store = SessionStore(Settings(query_timeout_seconds=0.01), gateway)
    session = await store.login("student", "password")
    with pytest.raises(AppError) as exc:
        async with store.use(session.token):
            await asyncio.Event().wait()
    assert exc.value.status == 504
    assert not store.sessions
    session.connection.close.assert_awaited_once()


async def test_capacity_counts_pending_logins(gateway):
    entered = asyncio.Event()
    release = asyncio.Event()
    original_connect = gateway.connect.side_effect

    async def slow_connect(*args):
        entered.set()
        await release.wait()
        return await original_connect(*args)

    gateway.connect.side_effect = slow_connect
    store = SessionStore(Settings(max_sessions=1), gateway)
    task = asyncio.create_task(store.login("one", "password"))
    await entered.wait()
    with pytest.raises(AppError) as exc:
        await store.login("two", "password")
    assert exc.value.code == "session_capacity"
    release.set()
    await task
    await store.close_all()


async def test_failed_login_releases_capacity(gateway):
    gateway.connect = AsyncMock(
        side_effect=AppError(401, "authentication_failed", "Invalid credentials.")
    )
    store = SessionStore(Settings(), gateway)
    with pytest.raises(AppError):
        await store.login("student", "password")
    assert store.pending_logins == 0 and not store.sessions


def test_limiter_window_expires_and_global_limit_is_bounded():
    clock = [0]
    limiter = LoginLimiter(Settings(login_global_attempts=2), clock=lambda: clock[0])
    limiter.check("one")
    limiter.check("two")
    with pytest.raises(AppError):
        limiter.check("three")
    assert len(limiter.attempts) == 2
    clock[0] = 301
    limiter.check("three")
    assert len(limiter.attempts) == 1


async def test_cancellation_releases_lock_and_connection(gateway):
    store = SessionStore(Settings(), gateway)
    session = await store.login("student", "password")
    with pytest.raises(asyncio.CancelledError):
        async with store.use(session.token):
            raise asyncio.CancelledError
    assert not store.sessions and not session.lock.locked()
    session.connection.close.assert_awaited_once()


@pytest.mark.parametrize(
    ("code", "closed"), [("ORA-01031", False), ("ORA-00942", False), ("ORA-03113", True)]
)
async def test_oracle_errors_preserve_only_healthy_connections(gateway, code, closed):
    from test_oracle import driver_error

    store = SessionStore(Settings(), gateway)
    session = await store.login("student", "password")
    with pytest.raises(AppError):
        async with store.use(session.token):
            raise driver_error(code)
    assert session.closed is closed
    assert bool(store.sessions) is not closed
    await store.close_all()
