from unittest.mock import AsyncMock

import pytest
from conftest import ORIGIN, login


def authorized(client):
    response = login(client)
    return {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


@pytest.mark.parametrize(
    "endpoint,body",
    [
        ("/sql/execute", {"sql": "DELETE FROM t", "confirmed": True}),
        ("/sql/prepare", {"sql": "SELECT 1 FROM dual"}),
        ("/sql/transaction", {"action": "commit", "confirmed": True}),
        (
            "/objects/create",
            {"kind": "view", "name": "v", "select_sql": "SELECT 1 n FROM dual", "confirmed": True},
        ),
    ],
)
def test_mutations_require_session_origin_and_both_tokens(client, endpoint, body):
    assert client.post("/api" + endpoint, json=body, headers=ORIGIN).status_code == 401
    headers = authorized(client)
    assert client.post("/api" + endpoint, json=body, headers=ORIGIN).status_code == 403
    assert (
        client.post(
            "/api" + endpoint, json=body, headers={**headers, "Origin": "https://evil.example"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api" + endpoint, json=body, headers={**headers, "X-Session-Token": "stale"}
        ).status_code
        == 409
    )


def test_confirmation_blocks_all_execution(client, gateway):
    headers = authorized(client)
    response = client.post(
        "/api/sql/execute", json={"sql": "SELECT 1 FROM dual; DROP TABLE t"}, headers=headers
    )
    assert response.status_code == 409
    assert not gateway.connections[0].executions


def test_visual_preview_is_validated_and_never_executes(client, gateway):
    headers = authorized(client)
    body = {
        "kind": "table",
        "name": "example",
        "columns": [
            {"name": "id", "data_type": "NUMBER", "precision": 10, "primary_key": True},
            {"name": "name", "data_type": "VARCHAR2", "size": 100},
        ],
    }
    response = client.post("/api/objects/preview", json=body, headers=headers)
    assert response.status_code == 200
    assert 'CREATE TABLE "EXAMPLE"' in response.json()["sql"]
    assert '"ID" NUMBER(10) NOT NULL' in response.json()["sql"]
    assert 'PRIMARY KEY ("ID")' in response.json()["sql"]
    assert not gateway.connections[0].executions
    body["name"] = 'x"; DROP TABLE t--'
    assert client.post("/api/objects/preview", json=body, headers=headers).status_code == 422


@pytest.mark.parametrize(
    "definition",
    [
        {"kind": "view", "name": "v", "select_sql": "SELECT 1 FROM dual; DROP TABLE t"},
        {"kind": "view", "name": "v", "select_sql": "DELETE FROM t"},
        {"kind": "table", "name": "t", "columns": [{"name": "c", "data_type": "VARCHAR2"}]},
        {
            "kind": "table",
            "name": "t",
            "columns": [{"name": "c", "data_type": "NUMBER"}, {"name": "C", "data_type": "DATE"}],
        },
        {
            "kind": "table",
            "name": "t",
            "columns": [{"name": "c", "data_type": "CLOB", "primary_key": True}],
        },
    ],
)
def test_visual_invalid_definition_feedback(client, definition):
    response = client.post("/api/objects/preview", json=definition, headers=authorized(client))
    assert response.status_code == 422
    assert response.json()["error"]["message"]


def test_transaction_control_is_confirmed_and_serialized(client, gateway):
    headers = authorized(client)
    connection = gateway.connections[0]
    connection.transaction_in_progress = False
    connection.commit = AsyncMock()
    connection.rollback = AsyncMock()
    assert (
        client.post("/api/sql/transaction", json={"action": "commit"}, headers=headers).status_code
        == 409
    )
    response = client.post(
        "/api/sql/transaction", json={"action": "commit", "confirmed": True}, headers=headers
    )
    assert response.json() == {"action": "commit", "transaction_pending": False}
    connection.commit.assert_awaited_once()
    response = client.post(
        "/api/sql/transaction", json={"action": "rollback", "confirmed": True}, headers=headers
    )
    assert response.status_code == 200
    connection.rollback.assert_awaited_once()


def test_sql_body_bounded_separately_from_login(client):
    headers = authorized(client)
    response = client.post(
        "/api/sql/prepare", json={"sql": "SELECT '" + "x" * 9000 + "' FROM dual"}, headers=headers
    )
    assert response.status_code == 200
    assert (
        client.post("/api/sql/prepare", json={"sql": "x" * 65537}, headers=headers).status_code
        == 422
    )
    assert (
        client.post("/api/sql/prepare", json={"sql": "x" * 524288}, headers=headers).status_code
        == 413
    )
