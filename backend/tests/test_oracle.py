import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import oracledb
import pytest
from conftest import FakeConnection

from app.config import Settings
from app.errors import AppError, oracle_error
from app.oracle import IDENTITY_SQL, OracleGateway


def driver_error(code):
    return oracledb.DatabaseError(SimpleNamespace(full_code=code, message="secret host and SQL"))


async def test_real_gateway_uses_configured_target_and_checks_identity(monkeypatch):
    connection = FakeConnection([[], [("STUDENT", "STUDENT", "FREEPDB1", "FREE", None)]])
    connect = AsyncMock(return_value=connection)
    monkeypatch.setattr(oracledb, "connect_async", connect)
    result, identity = await OracleGateway(Settings()).connect("student", "password")
    assert result is connection
    assert identity["username"] == "STUDENT"
    assert connect.call_args.kwargs["host"] == "127.0.0.1"
    assert connect.call_args.kwargs["port"] == 11521
    assert connect.call_args.kwargs["service_name"] == "FREEPDB1"
    assert "mode" not in connect.call_args.kwargs
    assert connection.executions[1][0] == IDENTITY_SQL
    assert all(execution[3].closed for execution in connection.executions)


@pytest.mark.parametrize(
    "identity",
    [
        [],
        [("OTHER", "OTHER", "FREEPDB1", "FREE", None)],
        [("STUDENT", "STUDENT", "FREEPDB1", "FREE", "PROXY")],
    ],
)
async def test_unverified_identity_is_closed(monkeypatch, identity):
    connection = FakeConnection([[], identity])
    monkeypatch.setattr(oracledb, "connect_async", AsyncMock(return_value=connection))
    with pytest.raises(AppError) as exc:
        await OracleGateway(Settings()).connect("student", "password")
    assert exc.value.code == "identity_error"
    connection.close.assert_awaited_once()


@pytest.mark.parametrize(
    ("code", "status"),
    [("ORA-01017", 401), ("ORA-28000", 401), ("ORA-12541", 503), ("DPY-6005", 503)],
)
async def test_authentication_and_network_errors(monkeypatch, code, status):
    monkeypatch.setattr(oracledb, "connect_async", AsyncMock(side_effect=driver_error(code)))
    with pytest.raises(AppError) as exc:
        await OracleGateway(Settings()).connect("student", "password")
    assert exc.value.status == status and "secret" not in str(exc.value)


async def test_identity_timeout_releases_connection(monkeypatch):
    connection = FakeConnection()
    cursor = connection.cursor()
    cursor.execute = AsyncMock(side_effect=lambda *args: None)

    async def block(*args):
        await asyncio.Event().wait()

    cursor.execute.side_effect = block
    connection.cursor = lambda: cursor
    monkeypatch.setattr(oracledb, "connect_async", AsyncMock(return_value=connection))
    with pytest.raises(AppError) as exc:
        await OracleGateway(Settings(query_timeout_seconds=0.01)).connect("student", "password")
    assert exc.value.status == 504
    assert exc.value.code == "initialization_timeout"
    connection.close.assert_awaited_once()


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("ORA-01031", 403),
        ("ORA-00942", 404),
        ("ORA-00904", 404),
        ("ORA-03113", 401),
        ("DPY-4024", 504),
        ("ORA-99999", 502),
    ],
)
def test_query_errors_are_sanitized(code, status, caplog):
    error = oracle_error(driver_error(code))
    assert error.status == status
    assert "secret" not in error.message + caplog.text


async def test_initialization_does_not_consume_connection_budget(monkeypatch):
    connection = FakeConnection([[], [("STUDENT", "STUDENT", "FREEPDB1", "FREE", None)]])
    cursor = connection.cursor()
    original_execute = cursor.execute

    async def slow_initialize(*args, **kwargs):
        # Already connected: post-authentication SQL must use the query budget.
        await asyncio.sleep(0.03)
        return await original_execute(*args, **kwargs)

    cursor.execute = slow_initialize
    connection.cursor = lambda: cursor
    monkeypatch.setattr(oracledb, "connect_async", AsyncMock(return_value=connection))
    result, _ = await OracleGateway(
        Settings(connect_timeout_seconds=0.01, query_timeout_seconds=1)
    ).connect("student", "password")
    assert result is connection
    connection.close.assert_not_awaited()


async def test_connection_timeout_is_distinct_from_initialization_timeout(monkeypatch):
    async def blocked_connect(**kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(oracledb, "connect_async", blocked_connect)
    with pytest.raises(AppError) as exc:
        await OracleGateway(Settings(connect_timeout_seconds=0.01)).connect("student", "password")
    assert exc.value.code == "connect_timeout"


def test_explicit_target_matches_successful_easy_connect_target():
    explicit = oracledb.ConnectParams(host="127.0.0.1", port=11521, service_name="FREEPDB1")
    easy = oracledb.ConnectParams()
    easy.parse_connect_string("127.0.0.1:11521/FREEPDB1")
    assert explicit.get_connect_string() == easy.get_connect_string()
