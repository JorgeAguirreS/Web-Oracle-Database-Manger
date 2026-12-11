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
        await OracleGateway(Settings(connect_timeout_seconds=0.01)).connect("student", "password")
    assert exc.value.status == 504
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
