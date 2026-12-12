from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import oracledb
import pytest

from app.errors import AppError
from app.sql import SqlInput, execute_script, prepare, split_script


@pytest.mark.parametrize(
    "literal",
    [
        "'one;two'",
        "'can''t;split'",
        "q'[one;two]'",
        "nq'{one;two}'",
        "q'!one;two!'",
        '"semi;column"',
    ],
)
def test_split_preserves_oracle_literals(literal):
    script = f"-- Header\nSELECT {literal} FROM dual; /* ; */ SELECT 2 FROM dual;"
    parts = split_script(script)
    assert len(parts) == 2
    assert literal in parts[0]["sql"]
    assert parts[0]["line"] == 2


def test_plsql_slash_and_statement_lines():
    script = (
        "BEGIN\n NULL;\n NULL;\nEND;\n/\nSELECT 1 FROM dual;\n"
        "CREATE OR REPLACE PROCEDURE p AS BEGIN NULL; END;\n/"
    )
    parts = split_script(script)
    assert [p["kind"] for p in parts] == ["plsql", "query", "ddl"]
    assert parts[0]["sql"].endswith("END;")
    assert parts[1]["line"] == 6
    assert parts[2]["sql"].endswith("END;")


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "-- only comment",
        "SELECT 'oops FROM dual",
        "/* oops",
        "SET SERVEROUTPUT ON",
        "CONNECT admin",
        "ALTER SESSION SET CURRENT_SCHEMA = SYS",
        "SELECT * FROM t FOR UPDATE",
        "WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        "SELECT 1 FROM dual;" * 21,
    ],
)
def test_invalid_or_unsupported_scripts(sql):
    with pytest.raises(AppError):
        prepare(sql)


def test_preflight_requires_confirmation_for_entire_script():
    plan = prepare("SELECT 1 FROM dual; DELETE FROM t; COMMIT;")
    assert plan["requires_confirmation"]
    assert [p["kind"] for p in plan["statements"]] == ["query", "dml", "transaction"]
    assert not prepare("WITH n AS (SELECT 1 x FROM dual) SELECT x FROM n")["requires_confirmation"]


def test_sql_size_is_bounded_in_utf8_bytes():
    with pytest.raises(AppError, match="64 KiB"):
        SqlInput(sql="SELECT '" + "界" * 22000 + "' FROM dual")


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.warning = None
        self.rowcount = 3
        self.description = [SimpleNamespace(name="VALUE", type_code=oracledb.DB_TYPE_NUMBER)]
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def prepare(self, sql, **options):
        self.connection.sql.append(sql)
        assert options == {"cache_statement": False}

    def bindnames(self):
        return ["ID"]

    async def execute(self, statement, parameters, **options):
        self.connection.parameters.append(parameters)
        if self.connection.failure:
            raise self.connection.failure
        self.rows = iter(self.connection.rows)

    async def fetchone(self):
        self.connection.fetches += 1
        return next(self.rows, None)


class Connection:
    def __init__(self, rows=(), failure=None):
        self.sql = []
        self.parameters = []
        self.rows = rows
        self.failure = failure
        self.fetches = 0
        self.transaction_in_progress = True
        self.autocommit = True
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.cursors = []

    def cursor(self):
        cursor = Cursor(self)
        self.cursors.append(cursor)
        return cursor


async def test_no_statement_executes_without_full_confirmation():
    connection = Connection()
    with pytest.raises(AppError, match="Review and confirm"):
        await execute_script(connection, SqlInput(sql="SELECT 1 FROM dual; DELETE FROM t"))
    assert not connection.sql


async def test_query_limits_binds_exact_numbers_and_cursor_cleanup():
    connection = Connection([(Decimal("123456789012345678901234567890"),)] * 1000)
    result = await execute_script(
        connection, SqlInput(sql="SELECT :id FROM dual", binds={"id": 2, "unused": 3})
    )
    assert "WHERE ROWNUM <= 201" in connection.sql[0]
    assert connection.parameters == [{"ID": 2}]
    assert connection.fetches == 201
    preview = result["results"][0]["preview"]
    assert len(preview["rows"]) == 200 and preview["has_more"]
    assert preview["rows"][0][0] == "123456789012345678901234567890"
    assert connection.cursors[0].closed and connection.cursors[0].prefetchrows == 0


async def test_dml_keeps_transaction_uncommitted():
    connection = Connection()
    result = await execute_script(
        connection, SqlInput(sql="DELETE FROM t WHERE id = :id", binds={"id": 1}, confirmed=True)
    )
    assert result["transaction_pending"]
    assert result["results"][0]["row_count"] == 3
    assert not connection.autocommit
    connection.commit.assert_not_awaited()
    connection.rollback.assert_not_awaited()


async def test_error_is_sanitized_and_stops_script_without_auto_rollback():
    error = oracledb.DatabaseError(
        SimpleNamespace(full_code="ORA-00001", message="secret SQL password literal", offset=9)
    )
    connection = Connection(failure=error)
    result = await execute_script(
        connection, SqlInput(sql="INSERT INTO t VALUES (1); DELETE FROM t;", confirmed=True)
    )
    assert len(result["results"]) == 1 and not result["completed"]
    assert result["results"][0]["error"]["code"] == "ORA-00001"
    assert "secret" not in str(result)
    assert result["transaction_pending"]
    connection.rollback.assert_not_awaited()


async def test_fatal_driver_error_propagates_to_session_cleanup():
    error = oracledb.DatabaseError(SimpleNamespace(full_code="ORA-03113"))
    with pytest.raises(oracledb.DatabaseError):
        await execute_script(Connection(failure=error), SqlInput(sql="SELECT 1 FROM dual"))
