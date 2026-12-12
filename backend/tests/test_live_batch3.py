"""Opt-in disposable metadata objects and two local endpoints to the same authorized Oracle DB."""

import asyncio
import os
import uuid
from contextlib import suppress

import httpx
import oracledb
import pytest

from app.config import Settings
from app.main import create_app
from app.oracle import OracleGateway, close_connection
from app.profiles import Destination
from app.runtime import create_event_loop


@pytest.mark.live
def test_live_batch3_catalog_and_profile_switch(tmp_path):
    if os.getenv("ORACLE_LIVE_WRITE_TESTS") != "1":
        pytest.skip("Batch 3 live writes require explicit disposable-object opt-in.")
    username, password = os.getenv("ORACLE_TEST_USERNAME"), os.getenv("ORACLE_TEST_PASSWORD")
    if not username or not password:
        pytest.fail("Provide authorized credentials through temporary environment variables.")
    with asyncio.Runner(loop_factory=create_event_loop) as runner:
        runner.run(verify_batch3(username, password, tmp_path))


async def verify_batch3(username, password, tmp_path):
    base = Settings.from_env()
    primary = base.approved_destinations[0]
    relays = set()

    async def relay(reader, writer):
        task = asyncio.current_task()
        relays.add(task)
        upstream = None
        try:
            incoming, upstream = await asyncio.open_connection(primary.host, primary.port)

            async def pump(source, target):
                while chunk := await source.read(65536):
                    target.write(chunk)
                    await target.drain()
                target.close()

            await asyncio.gather(pump(reader, upstream), pump(incoming, writer))
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()
            if upstream:
                upstream.close()
            relays.discard(task)

    # Test-only loopback relay gives a second real network destination without VPS changes.
    proxy = await asyncio.start_server(relay, "127.0.0.1", 0)
    secondary = Destination(
        id="secondary-test",
        label="Disposable local relay",
        host="127.0.0.1",
        port=proxy.sockets[0].getsockname()[1],
        service=primary.service,
    )
    settings = Settings(
        **{
            **base.model_dump(),
            "oracle_destinations": [primary, secondary],
            "profile_store_path": str(tmp_path / "profiles.json"),
        }
    )
    application = create_app(settings)
    observer, identity = await OracleGateway(settings).connect(username, password)
    prefix = "ODM_B3_" + uuid.uuid4().hex[:12].upper()
    names = {
        kind: prefix + suffix
        for kind, suffix in [
            ("table", "_T"),
            ("views", "_V"),
            ("packages", "_PK"),
            ("procedures", "_P"),
            ("functions", "_F"),
            ("sequences", "_S"),
            ("triggers", "_TR"),
            ("indexes", "_IX"),
        ]
    }
    cleanup = [
        ("VIEW", names["views"]),
        ("TRIGGER", names["triggers"]),
        ("INDEX", names["indexes"]),
        ("PACKAGE", names["packages"]),
        ("PROCEDURE", names["procedures"]),
        ("FUNCTION", names["functions"]),
        ("SEQUENCE", names["sequences"]),
        ("TABLE", names["table"]),
    ]
    owned = False
    try:
        with observer.cursor() as cursor:
            await cursor.execute(
                "SELECT COUNT(*) FROM user_objects WHERE SUBSTR(object_name,1,:length) = :prefix",
                {"length": len(prefix), "prefix": prefix},
            )
            assert (await cursor.fetchone())[0] == 0
        owned = True
        async with application.router.lifespan_context(application):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application), base_url="http://test"
            ) as client:
                client.headers["Origin"] = settings.allowed_origins[0]
                login = await client.post(
                    "/api/auth/login",
                    json={"username": username, "password": password, "destination_id": primary.id},
                )
                assert login.status_code == 200, "Oracle authentication failed."
                csrf = login.json()["csrf_token"]
                client.headers.update({"X-CSRF-Token": csrf, "X-Session-Token": csrf})

                async def execute(sql):
                    response = await client.post(
                        "/api/sql/execute", json={"sql": sql, "confirmed": True}
                    )
                    assert response.status_code == 200, "Live SQL API failed."
                    data = response.json()
                    assert data["completed"], [
                        r.get("error", {}).get("code") for r in data["results"]
                    ]
                    return data

                await execute(
                    f'CREATE TABLE "{names["table"]}" (id NUMBER PRIMARY KEY, label VARCHAR2(50))'
                )
                statements = [
                    f'CREATE VIEW "{names["views"]}" AS SELECT id,label FROM "{names["table"]}"',
                    f'CREATE SEQUENCE "{names["sequences"]}" START WITH 10 INCREMENT BY 2 CACHE 20',
                    f'CREATE INDEX "{names["indexes"]}" ON "{names["table"]}" (UPPER(label))',
                    f'CREATE PROCEDURE "{names["procedures"]}" (p_value IN NUMBER) '
                    "AUTHID CURRENT_USER AS BEGIN NULL; END;",
                    f'CREATE FUNCTION "{names["functions"]}" (p_value IN NUMBER) '
                    "RETURN NUMBER AUTHID CURRENT_USER AS BEGIN RETURN p_value; END;",
                    f'CREATE PACKAGE "{names["packages"]}" AUTHID CURRENT_USER AS '
                    "FUNCTION value_for(p_value NUMBER) RETURN NUMBER; END;",
                    f'CREATE PACKAGE BODY "{names["packages"]}" AS FUNCTION '
                    "value_for(p_value NUMBER) RETURN NUMBER IS BEGIN RETURN p_value; END; END;",
                    f'CREATE TRIGGER "{names["triggers"]}" BEFORE INSERT ON "{names["table"]}" '
                    "FOR EACH ROW BEGIN NULL; END;",
                ]
                for statement in statements:
                    await execute(statement)
                for category, name in names.items():
                    if category == "table":
                        continue
                    listing = await client.get(
                        f"/api/catalog/{category}", params={"search": prefix}
                    )
                    assert listing.status_code == 200, f"Catalog listing failed: {category}"
                    assert any(item["name"] == name for item in listing.json()["items"])
                    detail = await client.get(
                        f"/api/catalog/{category}/detail",
                        params={"name": name, "owner": identity["schema"]},
                    )
                    assert detail.status_code == 200, (
                        f"Catalog detail failed: {category}, "
                        f"{detail.json().get('error', {}).get('code')}"
                    )
                    data = detail.json()
                    assert data["properties"]["Name"] == name
                    if category in {"packages", "procedures", "functions", "triggers"}:
                        assert data["source"]["lines"]
                    if category == "indexes":
                        assert next(
                            s for s in data["sections"] if s["title"] == "Index expressions"
                        )["rows"]
                preview = await client.get(
                    "/api/catalog/views/preview", params={"name": names["views"]}
                )
                assert preview.status_code == 200 and preview.json()["preview"]["rows"] == []
                for category in ["users", "tablespaces"]:
                    listing = await client.get(f"/api/catalog/{category}")
                    assert listing.status_code == 200 and listing.json()["items"]
                    name = (
                        identity["username"]
                        if category == "users"
                        else listing.json()["items"][0]["name"]
                    )
                    detail = await client.get(
                        f"/api/catalog/{category}/detail", params={"name": name}
                    )
                    assert detail.status_code == 200, f"Administrative metadata failed: {category}"
                before = await execute(
                    "SELECT last_number FROM user_sequences "
                    f"WHERE sequence_name = '{names['sequences']}'"
                )
                await client.get(
                    "/api/catalog/sequences/detail", params={"name": names["sequences"]}
                )
                after = await execute(
                    "SELECT last_number FROM user_sequences "
                    f"WHERE sequence_name = '{names['sequences']}'"
                )
                assert (
                    before["results"][0]["preview"]["rows"]
                    == after["results"][0]["preview"]["rows"]
                )
                saved = await client.post(
                    "/api/profiles",
                    json={"label": "Disposable destination", "destination_id": secondary.id},
                )
                assert saved.status_code == 200
                profile = saved.json()
                changed = await client.put(
                    f"/api/profiles/{profile['id']}",
                    json={
                        "label": "Reviewed destination",
                        "destination_id": secondary.id,
                        "revision": profile["revision"],
                    },
                )
                assert changed.status_code == 200
                await execute(f"INSERT INTO \"{names['table']}\" (id,label) VALUES (1,'pending')")
                blocked = await client.post(
                    "/api/auth/switch",
                    json={
                        "username": username,
                        "password": password,
                        "profile_id": profile["id"],
                        "profile_revision": changed.json()["revision"],
                        "confirmed": True,
                    },
                )
                assert (
                    blocked.status_code == 409
                    and blocked.json()["error"]["code"] == "transaction_pending"
                )
                await execute("ROLLBACK")
                switched = await client.post(
                    "/api/auth/switch",
                    json={
                        "username": username,
                        "password": password,
                        "profile_id": profile["id"],
                        "profile_revision": changed.json()["revision"],
                        "confirmed": True,
                    },
                )
                assert switched.status_code == 200
                assert switched.json()["destination"]["id"] == secondary.id
                assert switched.json()["csrf_token"] != csrf
                assert (await client.get("/api/tables")).status_code == 409
                csrf = switched.json()["csrf_token"]
                client.headers.update({"X-CSRF-Token": csrf, "X-Session-Token": csrf})
                assert (await client.get("/api/tables")).status_code == 200
                assert (await client.get("/api/profiles")).json()["profiles"] == []
                switched_back = await client.post(
                    "/api/auth/switch",
                    json={
                        "username": username,
                        "password": password,
                        "destination_id": primary.id,
                        "confirmed": True,
                    },
                )
                assert switched_back.status_code == 200
                csrf = switched_back.json()["csrf_token"]
                client.headers.update({"X-CSRF-Token": csrf, "X-Session-Token": csrf})
                assert (await client.get("/api/profiles")).json()["profiles"][0][
                    "label"
                ] == "Reviewed destination"
                assert (
                    await client.request(
                        "DELETE",
                        f"/api/profiles/{profile['id']}",
                        json={"revision": changed.json()["revision"], "confirmed": True},
                    )
                ).status_code == 200
                assert (await client.post("/api/auth/logout", json={})).status_code == 200
    finally:
        try:
            if owned:
                for kind, name in cleanup:
                    try:
                        with observer.cursor() as cursor:
                            await cursor.execute(
                                f'DROP {kind} "{name}"' + (" PURGE" if kind == "TABLE" else "")
                            )
                    except oracledb.Error as exc:
                        if getattr(exc.args[0], "full_code", "") not in {
                            "ORA-00942",
                            "ORA-04043",
                            "ORA-02289",
                            "ORA-04080",
                            "ORA-01418",
                        }:
                            raise AssertionError(
                                f"Cleanup failed for disposable object {name}."
                            ) from None
                with observer.cursor() as cursor:
                    await cursor.execute(
                        "SELECT COUNT(*) FROM user_objects "
                        "WHERE SUBSTR(object_name,1,:length) = :prefix",
                        {"length": len(prefix), "prefix": prefix},
                    )
                    assert (await cursor.fetchone())[0] == 0
        finally:
            await close_connection(observer)
            proxy.close()
            await proxy.wait_closed()
            for task in list(relays):
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(*list(relays), return_exceptions=True)
