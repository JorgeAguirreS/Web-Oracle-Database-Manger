import logging
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from conftest import FakeConnection, login

from app.auth_diagnostics import authentication_trace
from app.config import Settings
from app.errors import AppError
from app.oracle import OracleGateway


def test_dotenv_reads_are_fresh_and_process_overrides_are_preserved(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    path.write_text("CONNECT_TIMEOUT_SECONDS=10\nQUERY_TIMEOUT_SECONDS=15\n", encoding="utf-8")
    assert Settings.from_env(path).connect_timeout_seconds == 10
    path.write_text("CONNECT_TIMEOUT_SECONDS=30\nQUERY_TIMEOUT_SECONDS=30\n", encoding="utf-8")
    settings = Settings.from_env(path)
    assert settings.connect_timeout_seconds == settings.query_timeout_seconds == 30
    assert settings.request_timeouts == {"login_ms": 134000, "request_ms": 68000}
    monkeypatch.setenv("CONNECT_TIMEOUT_SECONDS", "20")
    assert Settings.from_env(path).connect_timeout_seconds == 20


async def test_diagnostics_show_stages_but_never_credentials_or_identity(monkeypatch, caplog):
    connection = FakeConnection([[], [("PRIVATE_USER", "PRIVATE_USER", "PRIVATE_DB", "DB", None)]])
    monkeypatch.setattr("oracledb.connect_async", AsyncMock(return_value=connection))
    with caplog.at_level(logging.INFO, logger="uvicorn.error.auth"):
        await OracleGateway(Settings(auth_diagnostics=True)).connect("PRIVATE_USER", "secret-value")
    for stage in ["oracle_connect", "session_initialize", "identity_execute", "identity_fetch"]:
        assert f"stage={stage} event=start" in caplog.text
        assert f"stage={stage} event=end outcome=ok" in caplog.text
    assert "elapsed_ms=" in caplog.text
    assert all(value not in caplog.text for value in ["PRIVATE_USER", "PRIVATE_DB", "secret-value"])


async def test_diagnostics_identify_stalled_identity_stage(monkeypatch, caplog):
    import asyncio

    connection = FakeConnection([[], []])
    cursor = connection.cursor()

    async def blocked_fetch():
        await asyncio.Event().wait()

    cursor.fetchone = blocked_fetch
    connection.cursor = lambda: cursor
    monkeypatch.setattr("oracledb.connect_async", AsyncMock(return_value=connection))
    with caplog.at_level(logging.INFO, logger="uvicorn.error.auth"), pytest.raises(AppError) as exc:
        await OracleGateway(Settings(auth_diagnostics=True, query_timeout_seconds=0.01)).connect(
            "PRIVATE_USER", "secret-value"
        )
    assert exc.value.code == "initialization_timeout"
    assert "stage=identity_fetch event=end outcome=cancelled" in caplog.text
    assert "stage=failed_connection_cleanup event=end outcome=ok" in caplog.text
    assert "secret-value" not in caplog.text
    connection.close.assert_awaited_once()


def test_route_diagnostics_include_cleanup_and_registration_without_session_tokens(
    client, app, caplog
):
    app.state.settings.auth_diagnostics = True
    with caplog.at_level(logging.INFO, logger="uvicorn.error.auth"):
        response = login(client)
    assert response.status_code == 200
    assert "stage=expired_session_cleanup event=end outcome=ok" in caplog.text
    assert "stage=session_register event=end outcome=ok" in caplog.text
    assert "stage=login_response event=end outcome=ok" in caplog.text
    assert response.json()["csrf_token"] not in caplog.text
    assert next(iter(app.state.sessions.sessions)) not in caplog.text
    assert "test-password" not in caplog.text


def test_disabled_diagnostics_emit_nothing(caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error.auth"), authentication_trace(False):
        pass
    assert "auth attempt=" not in caplog.text


def test_comparison_keeps_credentials_off_command_line_and_output(monkeypatch, capsys):
    from types import SimpleNamespace

    from app import diagnose_auth

    answers = iter(["private-username", "private-password"])
    monkeypatch.setattr(diagnose_auth.getpass, "getpass", lambda _: next(answers))
    monkeypatch.setattr(diagnose_auth.sys, "argv", ["diagnose_auth"])
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(diagnose_auth.subprocess, "run", run)
    assert diagnose_auth.main() == 0
    assert [command[-1] for command, _ in calls] == ["sync", "async", "application"]
    for command, kwargs in calls:
        assert "private-password" not in " ".join(command)
        assert "private-username" not in " ".join(command)
        assert "private-password" in kwargs["input"]
    output = capsys.readouterr()
    assert "private-password" not in output.out + output.err
    assert "private-username" not in output.out + output.err


def test_comparison_does_not_repeat_failed_credentials(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app import diagnose_auth

    monkeypatch.setattr(diagnose_auth.getpass, "getpass", lambda _: "private")
    monkeypatch.setattr(diagnose_auth.sys, "argv", ["diagnose_auth"])
    run = Mock(return_value=SimpleNamespace(returncode=2))
    monkeypatch.setattr(diagnose_auth.subprocess, "run", run)
    assert diagnose_auth.main() == 2
    run.assert_called_once()


@pytest.mark.parametrize("mode", ["sync", "async", "application"])
async def test_all_authentication_probes_use_the_approved_default_destination(monkeypatch, mode):
    from app import diagnose_auth
    from app.profiles import Destination

    settings = Settings(
        oracle_destinations=[
            Destination(
                id="approved",
                label="Approved",
                host="127.0.0.2",
                port=1522,
                service="OTHER",
            )
        ]
    )
    identity = ("STUDENT", "STUDENT", "OTHER", "DB", None)
    if mode == "sync":
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = identity
        connect = Mock(return_value=connection)
        monkeypatch.setattr("oracledb.connect", connect)
        diagnose_auth.sync_probe(settings, "student", "test-only")
        connection.close.assert_called_once()
    else:
        connection = FakeConnection([[], [identity]])
        connect = AsyncMock(return_value=connection)
        monkeypatch.setattr("oracledb.connect_async", connect)
        await diagnose_auth.async_probe(settings, "student", "test-only", mode)
        connection.close.assert_awaited_once()
    parameters = connect.call_args.kwargs
    assert (parameters["host"], parameters["port"], parameters["service_name"]) == (
        "127.0.0.2",
        1522,
        "OTHER",
    )
