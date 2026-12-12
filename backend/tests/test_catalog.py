from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import oracledb
import pytest
from conftest import FakeConnection, login

from app.catalog import KINDS, CatalogRepository, query, search_pattern


def denied():
    return oracledb.DatabaseError(SimpleNamespace(full_code="ORA-00942"))


@pytest.mark.parametrize("category", list(KINDS) + ["users", "tablespaces"])
def test_catalog_is_protected(client, category):
    assert client.get(f"/api/catalog/{category}").status_code == 401


def test_catalog_uses_session_binding_and_validates_categories(client):
    login(client)
    assert client.get("/api/catalog/views", headers={"X-Session-Token": "stale"}).status_code == 409
    assert client.get("/api/catalog/not-a-view").status_code == 422
    assert client.get("/api/catalog/views?offset=-1").status_code == 422


async def test_listing_binds_scope_search_and_pagination_without_executing_objects():
    connection = FakeConnection([[("OWNER", "X", "VALID")] * 101])
    result = await CatalogRepository().listing(
        connection, "OWNER", "sequences", "own", "x%_';", 100
    )
    assert result["has_more"] and len(result["items"]) == 100
    sql, binds, _, _ = connection.executions[0]
    assert binds["kind"] == "SEQUENCE" and binds["owner"] == "OWNER"
    assert binds["catalog_limit"] == 101 and binds["catalog_offset"] == 100
    assert "x%_';" not in sql
    assert "NEXTVAL" not in sql
    assert search_pattern("%_~") == "%~%~_~~%"


async def test_user_list_honestly_falls_back_without_password_columns():
    connection = FakeConnection([denied(), [("USER", "USER", None)]])
    result = await CatalogRepository().listing(connection, "USER", "users", "own", "", 0)
    assert result["restricted"] and result["source"] == "ALL_USERS"
    assert result["items"][0]["status"] is None
    assert all("PASSWORD" not in sql.upper() for sql, *_ in connection.executions)


async def test_tablespace_detail_handles_missing_global_metrics_without_fake_capacity():
    connection = FakeConnection(
        [
            denied(),
            [
                (
                    "USERS",
                    8192,
                    "ONLINE",
                    "PERMANENT",
                    "LOGGING",
                    "LOCAL",
                    "SYSTEM",
                    "AUTO",
                    "NO",
                    "NO",
                )
            ],
            [],
            [],
            denied(),
        ]
    )
    result = await CatalogRepository().tablespace_detail(connection, "USERS")
    assert result["properties"]["Name"] == "USERS"
    metrics = result["sections"][-1]
    assert metrics["restricted"] and metrics["rows"] == []
    assert "USER_TABLESPACES" in result["notes"][0]


async def test_basic_other_user_does_not_claim_account_or_privilege_information():
    connection = FakeConnection([denied(), [("OTHER", 9, datetime(2025, 1, 1), "NO", "N")]])
    result = await CatalogRepository().user_detail(connection, "SELF", "OTHER")
    assert "Account status" not in result["properties"]
    assert result["sections"] == []


async def test_source_character_pages_do_not_skip_a_partially_fitting_line():
    connection = FakeConnection([[("PACKAGE", i, "x" * 4000) for i in range(1, 25)]])
    result = await CatalogRepository().source(
        connection, {"owner": "S", "name": "P"}, "packages", 0
    )
    assert len(result["lines"]) == 16 and result["next_offset"] == 16
    assert result["has_more"] and result["truncated"]
    assert all(len(line["text"]) == 4000 for line in result["lines"])


async def test_metadata_query_is_bounded_and_keeps_numeric_precision():
    connection = FakeConnection([[(Decimal("999999999999999999999999999"),)] * 201])
    rows, more = await query(connection, "SELECT min_value FROM all_sequences")
    assert more and len(rows) == 200
    assert connection.fetch_limits == [201]
    assert connection.executions[0][2]["fetch_decimals"]
