from decimal import Decimal

import pytest
from conftest import ORIGIN, FakeConnection, login
from pydantic import ValidationError
from test_tables import column

from app.browsing import BrowseInput, RowFilter, browse_table, predicate
from app.errors import AppError


def metadata(name, kind):
    return {"name": name, "data_type": kind, "type_owner": None}


async def test_page_bounds_order_and_literals_never_enter_sql():
    connection = FakeConnection(
        [
            [("T",)],
            [column("ID"), column('Quoted"Name', "VARCHAR2")],
            [(None, 0)],
            [(Decimal(i), "label") for i in range(51)],
        ]
    )
    body = BrowseInput(
        name="T",
        limit=50,
        offset=50,
        sort_column='Quoted"Name',
        filters=[
            RowFilter(column='Quoted"Name', operator="contains", value="%_'; DROP TABLE T --"),
        ],
    )
    result = await browse_table(connection, "OWNER", body)
    sql, binds, options, cursor = connection.executions[-1]
    assert "DROP TABLE" not in sql and binds["filter_0"] == "%~%~_'; DROP TABLE T --%"
    assert 'ORDER BY browse_row."Quoted""Name" ASC NULLS LAST, browse_row.ROWID' in sql
    assert "OFFSET :page_offset ROWS FETCH NEXT :row_limit ROWS ONLY" in sql
    assert binds["page_offset"] == 50 and binds["row_limit"] == 51
    assert len(result["preview"]["rows"]) == 50 and result["preview"]["has_more"]
    assert result["preview"]["offset"] == 50 and connection.fetch_limits == [51]
    assert options["fetch_decimals"] and cursor.closed and cursor.prefetchrows == 0


@pytest.mark.parametrize(
    "value", ["NaN", "Infinity", "1,2", "1 OR 1=1", "1e126", "1e-131", "9" * 39]
)
def test_invalid_numeric_filters_are_rejected(value):
    with pytest.raises(AppError, match="Oracle number"):
        predicate(
            RowFilter(column="N", operator="eq", value=value), {"N": metadata("N", "NUMBER")}, 0
        )


def test_exact_decimal_timestamp_and_null_filters():
    number = "123456789012345678901234567890.1234"
    sql, binds = predicate(
        RowFilter(column="N", operator="gte", value=number), {"N": metadata("N", "NUMBER")}, 0
    )
    assert binds["filter_0"] == Decimal(number) and sql == '"N" >= :filter_0'
    sql, binds = predicate(
        RowFilter(column="D", operator="eq", value="2026-12-12T10:30:20.123456"),
        {"D": metadata("D", "TIMESTAMP(9)")},
        1,
    )
    assert "TO_TIMESTAMP" in sql and binds["filter_1"].endswith(".123456")
    sql, binds = predicate(
        RowFilter(column="N", operator="is_null"), {"N": metadata("N", "NUMBER")}, 2
    )
    assert sql == '"N" IS NULL' and not binds


@pytest.mark.parametrize(
    "value", ["2026-02-31", "12/12/2026", "2026-12-12T10:00:00Z", "2026-12-12T10:00:00.1234567"]
)
def test_ambiguous_or_invalid_datetime_filters_are_rejected(value):
    with pytest.raises(AppError, match="YYYY-MM-DD"):
        predicate(
            RowFilter(column="D", operator="eq", value=value), {"D": metadata("D", "DATE")}, 0
        )


async def test_untrusted_filter_or_sort_identifiers_never_execute_record_query():
    for body in [
        BrowseInput(name="T", filters=[RowFilter(column="ID; DROP", operator="eq", value="1")]),
        BrowseInput(name="T", sort_column="ID; DROP"),
    ]:
        connection = FakeConnection([[("T",)], [column()], [(None, 0)]])
        with pytest.raises(AppError):
            await browse_table(connection, "S", body)
        assert len(connection.executions) == 3


async def test_iot_uses_verified_primary_key_and_external_table_reports_preview_only():
    connection = FakeConnection([[("T",)], [column()], [("IOT", 0)], [("ID",)], [(1,)]])
    result = await browse_table(connection, "S", BrowseInput(name="T"))
    assert result["preview"]["ordering"] == "Primary key order"
    assert 'ORDER BY browse_row."ID"' in connection.executions[-1][0]
    external = FakeConnection([[("T",)], [column()], [(None, 1)], [(1,)]])
    result = await browse_table(external, "S", BrowseInput(name="T"))
    assert result["preview"]["paging_supported"] is False


@pytest.mark.parametrize(
    "changes",
    [
        {"offset": -1},
        {"offset": 10001},
        {"limit": 1000},
        {"direction": "ASC;DROP"},
        {"filters": [dict(column="N", operator="eq", value="1")] * 4},
    ],
)
def test_input_limits_cannot_be_bypassed(changes):
    with pytest.raises(ValidationError):
        BrowseInput(name="T", **changes)


def test_browse_post_requires_session_origin_and_both_tokens(client, gateway):
    assert client.post("/api/tables/browse", headers=ORIGIN, json={"name": "T"}).status_code == 401
    response = login(client)
    assert client.post("/api/tables/browse", headers=ORIGIN, json={"name": "T"}).status_code == 403
    headers = {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}
    gateway.connections[-1].steps.extend([[("T",)], [column()], [(None, 0)], [(1,)]])
    assert client.post("/api/tables/browse", headers=headers, json={"name": "T"}).status_code == 200
    assert (
        client.post(
            "/api/tables/browse", headers={**headers, "X-Session-Token": "old"}, json={"name": "T"}
        ).status_code
        == 409
    )
