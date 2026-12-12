from unittest.mock import AsyncMock

import pytest
from conftest import ORIGIN, login

from app.config import Settings
from app.errors import AppError
from app.main import create_app


def test_health_does_not_claim_oracle_connection(client, gateway):
    response = client.get("/api/health")
    assert response.json() == {"status": "ok", "oracle": "not_checked"}
    assert response.headers["cache-control"] == "no-store"
    gateway.connect.assert_not_called()


def test_public_config_only_contains_non_secret_display_data(client):
    assert client.get("/api/config").json() == {
        "database_label": "Oracle Database Free",
        "service": "FREEPDB1",
        "request_timeouts": {"login_ms": 69000, "request_ms": 38000},
        "destinations": [{"id": "default", "label": "Oracle Database Free", "service": "FREEPDB1"}],
    }


@pytest.mark.parametrize("path", ["/api/auth/me", "/api/tables", "/api/tables/detail?name=TEST"])
def test_private_endpoints_require_session(client, path):
    response = client.get(path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_expired"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"username": "", "password": "secret"},
        {"username": "   ", "password": "secret"},
        {"username": "USER", "password": ""},
        {"username": "USER[OTHER]", "password": "secret"},
        {"username": "USER", "password": "secret", "host": "attacker.example"},
        {"username": "USER", "password": "secret" * 1000},
    ],
)
def test_login_validation_never_echoes_password(client, gateway, body):
    response = client.post("/api/auth/login", json=body, headers=ORIGIN)
    assert response.status_code == 422
    assert "secret" not in response.text
    gateway.connect.assert_not_called()


def test_origin_and_json_required_even_for_login(client, gateway):
    for headers in [
        {},
        {"Origin": "https://attacker.example"},
        {**ORIGIN, "Sec-Fetch-Site": "cross-site"},
    ]:
        assert client.post("/api/auth/login", json={}, headers=headers).status_code == 403
    assert client.post("/api/auth/login", content="username=x", headers=ORIGIN).status_code == 415
    assert (
        client.post("/api/auth/login", json={"large": "x" * 9000}, headers=ORIGIN).status_code
        == 413
    )
    gateway.connect.assert_not_called()


def test_login_me_logout_and_reconnect(client, gateway, app):
    response = login(client)
    assert response.status_code == 200
    payload = response.json()
    assert payload["user"]["username"] == "STUDENT"
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert "test-password" not in response.text + cookie
    assert len(app.state.sessions.sessions) == 1
    old_token = next(iter(app.state.sessions.sessions))
    assert old_token not in response.text
    assert client.get("/api/auth/me").json()["user"] == payload["user"]
    gateway.connections[0].ping.assert_awaited_once()
    assert login(client).status_code == 409
    assert client.post("/api/auth/logout", json={}, headers=ORIGIN).status_code == 403
    assert (
        client.post(
            "/api/auth/logout", json={}, headers={**ORIGIN, "X-CSRF-Token": payload["csrf_token"]}
        ).status_code
        == 200
    )
    gateway.connections[0].close.assert_awaited_once()
    assert client.get("/api/tables").status_code == 401
    assert login(client).status_code == 200
    assert next(iter(app.state.sessions.sessions)) != old_token


def test_expiration_closes_connection_on_next_request(client, app, gateway):
    login(client)
    session = next(iter(app.state.sessions.sessions.values()))
    session.touched -= 1801
    assert client.get("/api/auth/me").status_code == 401
    gateway.connections[0].close.assert_awaited_once()
    assert not app.state.sessions.sessions


def test_login_error_is_not_success(client, gateway):
    gateway.connect.side_effect = AppError(
        401, "authentication_failed", "Oracle authentication failed."
    )
    response = login(client)
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_login_rate_limit(client, gateway):
    gateway.connect.side_effect = AppError(
        401, "authentication_failed", "Oracle authentication failed."
    )
    for _ in range(8):
        assert login(client).status_code == 401
    response = login(client)
    assert response.status_code == 429 and response.headers["retry-after"] == "300"
    assert gateway.connect.await_count == 8


def test_tables_use_authenticated_connection_and_service(client, app, gateway):
    login(client)
    app.state.tables.list_tables = AsyncMock(return_value={"tables": ["Mixed Case"]})
    app.state.tables.inspect = AsyncMock(return_value={"table": "Mixed Case"})
    assert client.get("/api/tables").json() == {"tables": ["Mixed Case"]}
    assert client.get("/api/tables/detail", params={"name": "Mixed Case"}).status_code == 200
    app.state.tables.inspect.assert_awaited_once_with(
        gateway.connections[0], "STUDENT", "Mixed Case"
    )


def test_unexpected_error_is_sanitized(client, app):
    login(client)
    app.state.tables.list_tables = AsyncMock(side_effect=RuntimeError("sensitive SQL password"))
    response = client.get("/api/tables")
    assert response.status_code == 500
    assert "sensitive" not in response.text and "RuntimeError" not in response.text


def test_secure_production_cookie(gateway):
    from fastapi.testclient import TestClient

    app = create_app(
        Settings(
            app_env="production", cookie_secure=True, allowed_origins=("https://manager.example",)
        ),
        gateway,
    )
    with TestClient(app, base_url="https://manager.example") as client:
        response = client.post(
            "/api/auth/login",
            json={"username": "student", "password": "test"},
            headers={"Origin": "https://manager.example"},
        )
        assert response.status_code == 200
        assert "__Host-oracle_session=" in response.headers["set-cookie"]
        assert "Secure" in response.headers["set-cookie"]


def test_production_requires_https():
    with pytest.raises(ValueError):
        Settings(app_env="production")
    with pytest.raises(ValueError):
        Settings(app_env="production", cookie_secure=True)


def test_shutdown_closes_connections(gateway):
    from fastapi.testclient import TestClient

    app = create_app(Settings(), gateway)
    with TestClient(app) as client:
        login(client)
    gateway.connections[0].close.assert_awaited_once()


def test_table_requests_reject_a_different_sessions_token(client, app):
    login(client)
    app.state.tables.list_tables = AsyncMock(return_value={"tables": []})
    response = client.get("/api/tables", headers={"X-Session-Token": "another-session-token"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "session_changed"
    app.state.tables.list_tables.assert_not_called()


def test_expired_request_does_not_clear_a_new_browser_cookie(client, app):
    login(client)
    session = next(iter(app.state.sessions.sessions.values()))
    session.touched -= 1801
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_malformed_json_does_not_echo_secrets(client):
    response = client.post(
        "/api/auth/login",
        content='{"password":"private-value",',
        headers={**ORIGIN, "Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert "private-value" not in response.text
