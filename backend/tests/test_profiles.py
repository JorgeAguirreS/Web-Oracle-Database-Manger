import asyncio
import json

import pytest
from conftest import ORIGIN, login
from pydantic import ValidationError

from app.config import Settings
from app.errors import AppError
from app.profiles import Destination, ProfileInput, ProfileStore
from app.sessions import SessionStore


def headers(client):
    response = login(client)
    return {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


@pytest.mark.parametrize(
    "host",
    [
        "example.com",
        "127.0.0.1:1521",
        "http://127.0.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::",
        "::1%lo",
        "127.1",
        "2130706433",
    ],
)
def test_destinations_reject_hostnames_urls_and_ambiguous_addresses(host):
    with pytest.raises(ValidationError):
        Destination(id="x", label="Example", host=host, port=1521, service="FREEPDB1")


def test_configuration_supports_multiple_explicit_targets_and_rejects_duplicate_ids():
    targets = [
        Destination(id="one", label="One", host="127.0.0.1", port=1521, service="ONE"),
        Destination(id="two", label="Two", host="::1", port=1522, service="TWO"),
    ]
    settings = Settings(oracle_destinations=targets)
    assert [d.service for d in settings.approved_destinations] == ["ONE", "TWO"]
    with pytest.raises(ValidationError):
        Settings(oracle_destinations=[targets[0], targets[0]])


def test_destination_json_environment_overrides_dotenv_without_using_legacy_target(
    tmp_path, monkeypatch
):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    path = tmp_path / ".env"
    first = {
        "id": "file",
        "label": "File target",
        "host": "127.0.0.2",
        "port": 1522,
        "service": "FILE",
    }
    path.write_text("ORACLE_DESTINATIONS=" + json.dumps([first]), encoding="utf-8")
    assert Settings.from_env(path).approved_destinations[0].id == "file"
    second = {**first, "id": "process", "service": "PROCESS"}
    monkeypatch.setenv("ORACLE_DESTINATIONS", json.dumps([second, first]))
    assert [d.id for d in Settings.from_env(path).approved_destinations] == ["process", "file"]


def test_private_crud_revision_checks_and_no_credential_fields(client, app, gateway):
    auth = headers(client)
    assert (
        client.post(
            "/api/profiles", json={"label": "Private", "destination_id": "default"}, headers=ORIGIN
        ).status_code
        == 403
    )
    created = client.post(
        "/api/profiles", json={"label": "Private", "destination_id": "default"}, headers=auth
    )
    assert created.status_code == 200
    profile = created.json()
    assert profile["available"]
    assert client.get("/api/profiles").json()["profiles"] == [profile]
    assert (
        client.put(
            f"/api/profiles/{profile['id']}",
            json={"label": "New", "destination_id": "default", "revision": 9},
            headers=auth,
        ).status_code
        == 409
    )
    changed = client.put(
        f"/api/profiles/{profile['id']}",
        json={"label": "New", "destination_id": "default", "revision": 1},
        headers=auth,
    ).json()
    assert changed["revision"] == 2 and changed["label"] == "New"
    disk = json.loads(app.state.profiles.path.read_text())
    assert set(disk[0]) == {
        "id",
        "owner",
        "label",
        "destination_id",
        "destination_fingerprint",
        "revision",
    }
    assert "username" not in disk[0] and "password" not in disk[0]
    assert ProfileStore(app.state.settings).profiles[profile["id"]].label == "New"
    rejected = client.request(
        "DELETE", f"/api/profiles/{profile['id']}", json={"revision": 2}, headers=auth
    )
    assert rejected.status_code == 409
    deleted = client.request(
        "DELETE",
        f"/api/profiles/{profile['id']}",
        json={"revision": 2, "confirmed": True},
        headers=auth,
    )
    assert deleted.status_code == 200 and client.get("/api/profiles").json()["profiles"] == []
    gateway.connections[0].close.assert_not_awaited()


@pytest.mark.parametrize(
    "extra",
    [
        {"password": "not-accepted"},
        {"host": "169.254.169.254"},
        {"username": "someone"},
        {"port": 80},
    ],
)
def test_profile_model_has_no_arbitrary_destinations_or_credentials(extra):
    with pytest.raises(ValidationError):
        ProfileInput(label="Profile", destination_id="default", **extra)


def test_unapproved_target_never_reaches_driver(client, gateway):
    response = client.post(
        "/api/auth/login",
        json={"username": "student", "password": "fake", "destination_id": "forbidden"},
        headers=ORIGIN,
    )
    assert response.status_code == 422
    gateway.connect.assert_not_called()


async def test_profiles_are_private_and_destination_changes_require_review(tmp_path, gateway):
    settings = Settings(profile_store_path=str(tmp_path / "profiles.json"))
    sessions = SessionStore(settings, gateway)
    alice = await sessions.login("alice", "fake")
    bob = await sessions.login("bob", "fake")
    store = ProfileStore(settings)
    profile = await store.save(alice, ProfileInput(label="A", destination_id="default"))
    assert not store.listing(bob)["profiles"]
    with pytest.raises(AppError, match="not available"):
        store.get(bob, profile["id"])
    updated_settings = Settings(profile_store_path=str(store.path), oracle_service="OTHER")
    updated = ProfileStore(updated_settings)
    assert not updated.available(updated.profiles[profile["id"]])
    with pytest.raises(AppError, match="removed or changed"):
        updated.target(alice, profile["id"])
    await sessions.close_all()


async def test_failed_disk_write_preserves_previous_state(tmp_path, gateway, monkeypatch):
    settings = Settings(profile_store_path=str(tmp_path / "profiles.json"))
    sessions = SessionStore(settings, gateway)
    session = await sessions.login("student", "fake")
    store = ProfileStore(settings)

    def fail(_):
        raise OSError("private filesystem details")

    monkeypatch.setattr(store, "_write", fail)
    with pytest.raises(AppError, match="storage permissions"):
        await store.save(session, ProfileInput(label="A", destination_id="default"))
    assert store.profiles == {}
    await sessions.close_all()


async def test_switch_rejects_pending_work_and_keeps_old_connection_on_auth_failure(gateway):
    store = SessionStore(Settings(), gateway)
    old = await store.login("student", "fake")
    old.connection.transaction_in_progress = True
    with pytest.raises(AppError, match="Commit or roll back"):
        await store.switch(old.token, "student", "fake", old.destination)
    assert gateway.connect.await_count == 1
    old.connection.transaction_in_progress = False
    gateway.connect.side_effect = AppError(401, "authentication_failed", "Rejected")
    with pytest.raises(AppError, match="Rejected"):
        await store.switch(old.token, "student", "fake", old.destination)
    assert store.get(old.token) is old
    old.connection.close.assert_not_awaited()
    await store.close_all()


async def test_switch_rotates_tokens_and_closes_only_previous_session(gateway):
    store = SessionStore(Settings(), gateway)
    old = await store.login("student", "fake")
    other = await store.login("another", "fake")
    new = await store.switch(old.token, "newuser", "fake", old.destination)
    assert new.token != old.token and new.csrf_token != old.csrf_token
    assert new.identity["username"] == "NEWUSER"
    assert old.token not in store.sessions and store.get(other.token) is other
    old.connection.close.assert_awaited_once()
    other.connection.close.assert_not_awaited()
    await store.close_all()


async def test_logout_during_switch_cannot_publish_new_session(gateway):
    store = SessionStore(Settings(), gateway)
    old = await store.login("student", "fake")
    original = gateway.connect.side_effect
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(*args):
        started.set()
        await release.wait()
        return await original(*args)

    gateway.connect.side_effect = delayed
    switching = asyncio.create_task(store.switch(old.token, "student", "fake", old.destination))
    await started.wait()
    logout = asyncio.create_task(store.revoke(old.token))
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(AppError):
        await switching
    await logout
    assert not store.sessions
    for connection in gateway.connections:
        connection.close.assert_awaited_once()


def test_switch_route_requires_confirmation_and_rotates_cookie(client, gateway):
    auth = headers(client)
    previous = client.cookies.get("oracle_session")
    body = {"username": "another", "password": "fake", "destination_id": "default"}
    assert client.post("/api/auth/switch", json=body, headers=auth).status_code == 409
    response = client.post("/api/auth/switch", json={**body, "confirmed": True}, headers=auth)
    assert response.status_code == 200
    assert client.cookies.get("oracle_session") != previous
    assert client.get("/api/tables").status_code == 409  # old tab's session binding
    gateway.connections[0].close.assert_awaited_once()


def test_bad_profile_file_fails_closed(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text('[{"password":"must not be loaded"}]')
    with pytest.raises(RuntimeError, match="invalid or unreadable"):
        ProfileStore(Settings(profile_store_path=str(path)))


def test_switch_rejects_stale_profile_revision_before_oracle_login(client, gateway):
    auth = headers(client)
    profile = client.post(
        "/api/profiles",
        headers=auth,
        json={
            "label": "Reviewed",
            "destination_id": "default",
        },
    ).json()
    changed = client.put(
        f"/api/profiles/{profile['id']}",
        headers=auth,
        json={
            "label": "Changed",
            "destination_id": "default",
            "revision": 1,
        },
    )
    assert changed.status_code == 200
    body = {
        "username": "student",
        "password": "fake",
        "confirmed": True,
        "profile_id": profile["id"],
        "profile_revision": 1,
    }
    response = client.post("/api/auth/switch", headers=auth, json=body)
    assert response.status_code == 409 and response.json()["error"]["code"] == "profile_changed"
    assert gateway.connect.await_count == 1
    response = client.post("/api/auth/switch", headers=auth, json={**body, "profile_revision": 2})
    assert response.status_code == 200 and response.json()["profile"]["label"] == "Changed"


def test_late_logout_cannot_delete_replacement_cookie(client):
    auth = headers(client)
    previous = client.cookies.get("oracle_session")
    switched = client.post(
        "/api/auth/switch",
        headers=auth,
        json={
            "username": "nextuser",
            "password": "fake",
            "confirmed": True,
        },
    )
    assert switched.status_code == 200
    replacement = client.cookies.get("oracle_session")
    response = client.post(
        "/api/auth/logout",
        json={},
        headers={
            **auth,
            "Cookie": f"oracle_session={previous}",
        },
    )
    assert response.status_code == 200 and "set-cookie" not in response.headers
    assert client.cookies.get("oracle_session") == replacement


async def test_cancelled_switch_waits_for_old_connection_cleanup(gateway):
    store = SessionStore(Settings(), gateway)
    old = await store.login("student", "fake")
    closing, release, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def close():
        closing.set()
        await release.wait()
        closed.set()

    old.connection.close.side_effect = close
    switching = asyncio.create_task(store.switch(old.token, "next", "fake", old.destination))
    await closing.wait()
    switching.cancel()
    await asyncio.sleep(0)
    assert not switching.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await switching
    assert closed.is_set() and not store.sessions
    gateway.connections[-1].close.assert_awaited_once()
