"""Opt-in writes ONLY to this run's uniquely named, preflight-checked disposable objects."""

import asyncio
import os
import uuid

import httpx
import oracledb
import pytest

from app.config import Settings
from app.main import create_app
from app.oracle import OracleGateway, close_connection
from app.runtime import create_event_loop


@pytest.mark.live
def test_live_batch2_api_transactions_ddl_and_cleanup():
    if os.getenv("ORACLE_LIVE_WRITE_TESTS") != "1":
        pytest.skip("Disposable-object Oracle writes require ORACLE_LIVE_WRITE_TESTS=1.")
    username = os.getenv("ORACLE_TEST_USERNAME")
    password = os.getenv("ORACLE_TEST_PASSWORD")
    if not username or not password:
        pytest.fail("Provide authorized credentials through temporary environment variables.")
    with asyncio.Runner(loop_factory=create_event_loop) as runner:
        runner.run(verify_batch2(username, password))


async def verify_batch2(username, password):
    settings = Settings.from_env()
    application = create_app(settings)
    observer, _ = await OracleGateway(settings).connect(username, password)
    prefix = "ODM_B2_" + uuid.uuid4().hex[:12].upper()
    table, view, child = prefix + "_T", prefix + "_V", prefix + "_C"
    candidates = [("VIEW", view), ("TABLE", child), ("TABLE", table)]
    owned = False

    async def scalar(sql):
        with observer.cursor() as cursor:
            await cursor.execute(sql)
            return (await cursor.fetchone())[0]

    try:
        with observer.cursor() as cursor:
            await cursor.execute(
                "SELECT COUNT(*) FROM user_objects WHERE object_name IN (:a,:b,:c)",
                {"a": table, "b": view, "c": child},
            )
            assert (await cursor.fetchone())[0] == 0, "Disposable name collision; no changes made."
        owned = True
        async with application.router.lifespan_context(application):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application), base_url="http://test"
            ) as client:
                client.headers["Origin"] = settings.allowed_origins[0]
                login = await client.post(
                    "/api/auth/login", json={"username": username, "password": password}
                )
                assert login.status_code == 200, "Real API authentication failed."
                csrf = login.json()["csrf_token"]
                client.headers.update({"X-CSRF-Token": csrf, "X-Session-Token": csrf})

                async def post(path, body):
                    response = await client.post(path, json=body)
                    assert response.status_code == 200, f"API stage {path}: {response.status_code}"
                    return response.json()

                async def execute(sql, binds=None, success=True):
                    data = await post(
                        "/api/sql/execute", {"sql": sql, "binds": binds or {}, "confirmed": True}
                    )
                    codes = [r.get("error", {}).get("code") for r in data["results"]]
                    assert data["completed"] == success, f"SQL stage failed: {codes}"
                    return data

                definition = {
                    "kind": "table",
                    "name": table,
                    "columns": [
                        {"name": "id", "data_type": "NUMBER", "precision": 10, "primary_key": True},
                        {"name": "label", "data_type": "VARCHAR2", "size": 100},
                        {"name": "notes", "data_type": "CLOB"},
                    ],
                }
                preview = await post("/api/objects/preview", definition)
                assert "PRIMARY KEY" in preview["sql"]
                created = await post("/api/objects/create", {**definition, "confirmed": True})
                assert created["completed"], "Visual table creation failed."
                listing = await client.get("/api/tables")
                assert table in listing.json()["tables"]
                data = await execute(
                    f'INSERT INTO "{table}" (id,label) VALUES (:id,:label)',
                    {"id": 1, "label": "first; value"},
                )
                assert data["transaction_pending"] and data["results"][0]["row_count"] == 1
                assert await scalar(f'SELECT COUNT(*) FROM "{table}"') == 0
                await post("/api/sql/transaction", {"action": "rollback", "confirmed": True})
                assert await scalar(f'SELECT COUNT(*) FROM "{table}"') == 0
                await execute(
                    f"INSERT INTO \"{table}\" (id,label) VALUES (1, q'[quoted; value]'); COMMIT;"
                )
                assert await scalar(f'SELECT COUNT(*) FROM "{table}"') == 1
                await execute(f"UPDATE \"{table}\" SET label = 'changed' WHERE id = 1")
                await post("/api/sql/transaction", {"action": "commit", "confirmed": True})
                assert await scalar(f'SELECT label FROM "{table}" WHERE id = 1') == "changed"
                await execute(f'DELETE FROM "{table}" WHERE id = 1; ROLLBACK;')
                assert await scalar(f'SELECT COUNT(*) FROM "{table}"') == 1
                data = await execute(
                    f'INSERT INTO "{table}" (id) VALUES (2); '
                    f'INSERT INTO "{table}" (id) VALUES (1); DELETE FROM "{table}"',
                    success=False,
                )
                assert (
                    len(data["results"]) == 2 and data["results"][1]["error"]["code"] == "ORA-00001"
                )
                assert data["transaction_pending"]
                await post("/api/sql/transaction", {"action": "rollback", "confirmed": True})
                await execute(
                    f'INSERT INTO "{table}" (id) VALUES (3); SAVEPOINT before_more; '
                    f'INSERT INTO "{table}" (id) VALUES (4); ROLLBACK TO before_more; COMMIT;'
                )
                assert await scalar(f'SELECT COUNT(*) FROM "{table}" WHERE id = 4') == 0
                await execute(
                    f"BEGIN INSERT INTO \"{table}\" (id,label) VALUES (5, 'block; value'); "
                    "END;\n/\nCOMMIT;"
                )
                bounded = await execute("SELECT level n FROM dual CONNECT BY level <= 1000")
                assert len(bounded["results"][0]["preview"]["rows"]) == 200
                assert bounded["results"][0]["preview"]["has_more"]
                exact = await execute(
                    "SELECT 123456789012345678901234567890 n, "
                    "TO_CLOB(RPAD('x', 1000, 'x')) notes FROM dual"
                )
                assert (
                    exact["results"][0]["preview"]["rows"][0][0] == "123456789012345678901234567890"
                )
                assert exact["results"][0]["preview"]["rows"][0][1]["kind"] == "truncated"
                await execute(
                    f"ALTER TABLE \"{table}\" ADD (extra VARCHAR2(12 CHAR) DEFAULT 'ready')"
                )
                detail = await client.get("/api/tables/detail", params={"name": table})
                assert detail.status_code == 200
                assert "EXTRA" in [c["name"] for c in detail.json()["columns"]]
                view_definition = {
                    "kind": "view",
                    "name": view,
                    "select_sql": f'SELECT id,label FROM "{table}"',
                }
                result = await post("/api/objects/create", {**view_definition, "confirmed": True})
                assert result["completed"], "Visual view creation failed."
                objects = (await client.get("/api/objects")).json()["objects"]
                assert {"name": view, "kind": "VIEW"} in objects
                ddl = await client.get("/api/objects/ddl", params={"name": table, "kind": "TABLE"})
                assert ddl.status_code == 200, ddl.json().get("error")
                table_ddl = ddl.json()["sql"]
                assert (
                    "PRIMARY KEY" in table_ddl
                    and "DEFAULT 'ready'" in table_ddl
                    and "VARCHAR2(12 CHAR)" in table_ddl
                )
                ddl = await client.get("/api/objects/ddl", params={"name": view, "kind": "VIEW"})
                assert ddl.status_code == 200, "View DDL generation failed."
                view_ddl = ddl.json()["sql"]
                for restriction in [
                    "WITH READ ONLY",
                    f'WITH CHECK OPTION CONSTRAINT "{prefix}_VC"',
                ]:
                    await execute(
                        f'CREATE OR REPLACE VIEW "{view}" AS '
                        f'SELECT id,label FROM "{table}" WHERE id > 0 {restriction}'
                    )
                    restricted = await client.get(
                        "/api/objects/ddl", params={"name": view, "kind": "VIEW"}
                    )
                    assert restricted.status_code == 200, restricted.json().get("error")
                    await execute(f'DROP VIEW "{view}";')
                    await execute(restricted.json()["sql"])
                # Restore the original SELECT definition for the following round trip.
                await execute(f'DROP VIEW "{view}";')
                await execute(view_ddl)
                # A failing DDL can commit the preceding insert; verify from another connection.
                await execute(
                    f'INSERT INTO "{table}" (id) VALUES (6); CREATE TABLE "{table}" (id NUMBER)',
                    success=False,
                )
                assert await scalar(f'SELECT COUNT(*) FROM "{table}" WHERE id = 6') == 1
                denied = await execute("SELECT name FROM SYS.USER$", success=False)
                assert denied["results"][0]["error"]["code"] in {"ORA-00942", "ORA-01031"}
                # Re-execute exported DDL only after dropping this run's disposable objects.
                await execute(f'DROP VIEW "{view}"; DROP TABLE "{table}" PURGE;')
                await execute(table_ddl + "\n" + view_ddl)
                assert await scalar(f'SELECT COUNT(*) FROM "{view}"') == 0
                await execute(
                    f'CREATE TABLE "{child}" (id NUMBER, parent_id NUMBER, '
                    f'CONSTRAINT "{prefix}_FK" FOREIGN KEY(parent_id) REFERENCES "{table}"(id), '
                    f'CONSTRAINT "{prefix}_CK" CHECK (id > 0))'
                )
                child_ddl = await client.get(
                    "/api/objects/ddl", params={"name": child, "kind": "TABLE"}
                )
                assert child_ddl.status_code == 200
                assert (
                    "FOREIGN KEY" in child_ddl.json()["sql"] and "CHECK" in child_ddl.json()["sql"]
                )
                await execute(f'DROP TABLE "{child}" PURGE;')
                await execute(child_ddl.json()["sql"])
                await execute(f'INSERT INTO "{table}" (id) VALUES (7)')
                # Logout closes the connection and discards pending DML.
                assert (await client.post("/api/auth/logout", json={})).status_code == 200
                assert await scalar(f'SELECT COUNT(*) FROM "{table}" WHERE id = 7') == 0
                assert (await client.get("/api/objects")).status_code == 401
    finally:
        try:
            if owned:
                for kind, name in candidates:
                    try:
                        with observer.cursor() as cursor:
                            await cursor.execute(
                                f'DROP {kind} "{name}"' + (" PURGE" if kind == "TABLE" else "")
                            )
                    except oracledb.Error as exc:
                        if getattr(exc.args[0], "full_code", "") not in {"ORA-00942", "ORA-04043"}:
                            raise AssertionError(
                                f"Cleanup failed for disposable object {name}."
                            ) from None
                with observer.cursor() as cursor:
                    await cursor.execute(
                        "SELECT COUNT(*) FROM user_objects WHERE object_name IN (:a,:b,:c)",
                        {"a": table, "b": view, "c": child},
                    )
                    assert (await cursor.fetchone())[0] == 0, (
                        "Disposable object cleanup was incomplete."
                    )
        finally:
            await close_connection(observer)
