from datetime import datetime
from decimal import Decimal

import pytest
from conftest import FakeConnection

from app.errors import AppError
from app.tables import TableRepository, quote_identifier, serialize_cell


def column(name="ID", data_type="NUMBER", owner=None):
    return (name, data_type, "Y", 1, 22, 0, None, 38, 0, owner)


async def test_real_dictionary_list_and_metadata():
    connection = FakeConnection([[("Employees",)], [("Employees",)], [column()]])
    repository = TableRepository()
    assert await repository.list_tables(connection) == {"tables": ["Employees"]}
    name, columns = await repository.columns(connection, "Employees")
    assert name == "Employees" and columns[0]["precision"] == 38
    assert columns[0]["nullable"] is True
    assert "user_tables" in connection.executions[0][0]
    assert "user_tab_columns" in connection.executions[2][0]
    assert connection.executions[2][1] == {"table_name": "Employees"}


@pytest.mark.parametrize("row_count", [0, 1, 200, 201])
async def test_preview_is_limited_in_sql_and_fetch(row_count):
    connection = FakeConnection(
        [[("T",)], [column()], [(Decimal(index),) for index in range(row_count)]]
    )
    result = await TableRepository().inspect(connection, "STUDENT", "T")
    preview = result["preview"]
    assert len(preview["rows"]) == min(row_count, 200)
    assert preview["has_more"] is (row_count > 200)
    sql, binds, options, cursor = connection.executions[-1]
    assert 'FROM "STUDENT"."T" WHERE ROWNUM <= :row_limit' in sql
    assert binds == {"row_limit": 201} and connection.fetch_limits == [201]
    assert cursor.prefetchrows == 0 and cursor.closed
    assert options["fetch_decimals"] is True


async def test_untrusted_identifier_is_only_a_bind_and_never_selected():
    malicious = 'T"; DROP TABLE important --'
    connection = FakeConnection([[]])
    with pytest.raises(AppError) as exc:
        await TableRepository().inspect(connection, "STUDENT", malicious)
    assert exc.value.status == 404
    sql, binds, *_ = connection.executions[0]
    assert malicious not in sql and binds["table_name"] == malicious
    assert len(connection.executions) == 1


async def test_metadata_identifiers_are_quoted_and_case_is_preserved():
    name = 'Mixed " Case'
    connection = FakeConnection([[(name,)], [column('odd"column')], [(1,)]])
    await TableRepository().inspect(connection, 'schema"name', name)
    sql = connection.executions[-1][0]
    assert '"schema""name"."Mixed "" Case"' in sql
    assert '"odd""column"' in sql


@pytest.mark.parametrize("name", ["", "a\x00b", "x" * 129, "é" * 65])
def test_invalid_identifiers_are_rejected(name):
    with pytest.raises(AppError):
        quote_identifier(name)


async def test_large_and_specialized_types_are_safe_and_explicit():
    columns = [
        column("TEXT", "CLOB"),
        column("SECRET_OBJECT", "MY_TYPE", "STUDENT"),
        column("WHEN", "TIMESTAMP(9) WITH TIME ZONE"),
    ]
    connection = FakeConnection(
        [[("T",)], columns, [("x" * 501, None, "2026-01-01T12:30:00.123456789+03:00")]]
    )
    result = await TableRepository().inspect(connection, "STUDENT", "T")
    sql = connection.executions[-1][0]
    assert 'DBMS_LOB.SUBSTR("TEXT", 501, 1)' in sql
    assert 'NULL AS "SECRET_OBJECT"' in sql
    assert "FF9TZH:TZM" in sql
    row = result["preview"]["rows"][0]
    assert row[0] == {"kind": "truncated", "text": "x" * 500}
    assert row[1] == {"kind": "unsupported", "data_type": "MY_TYPE"}


def test_null_numbers_dates_and_unsafe_html_remain_accurate():
    assert serialize_cell(None, True, "VARCHAR2") is None
    assert (
        serialize_cell(Decimal("123456789012345678901234567890.123"), True, "NUMBER")
        == "123456789012345678901234567890.123"
    )
    assert serialize_cell(datetime(2026, 1, 1, 12, 30), True, "DATE") == "2026-01-01T12:30:00"
    assert (
        serialize_cell("<script>alert(1)</script>", True, "VARCHAR2") == "<script>alert(1)</script>"
    )
    assert serialize_cell(object(), True, "OTHER")["kind"] == "unsupported"


async def test_wide_table_preview_reports_omitted_columns():
    connection = FakeConnection(
        [[("T",)], [column(f"C{i}") for i in range(260)], [tuple(range(64))]]
    )
    result = await TableRepository().inspect(connection, "STUDENT", "T")
    assert len(result["columns"]) == 260
    assert result["preview"]["omitted_columns"] == 196
    assert len(result["preview"]["columns"]) == 64
