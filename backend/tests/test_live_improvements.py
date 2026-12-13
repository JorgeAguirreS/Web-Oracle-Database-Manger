"""Opt-in round trips and record browsing using only disposable owned objects."""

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
def test_live_ddl_roundtrips_and_filtered_pages():
    if os.getenv("ORACLE_LIVE_WRITE_TESTS") != "1":
        pytest.skip("Disposable-object writes require explicit live-test opt-in.")
    username, password = os.getenv("ORACLE_TEST_USERNAME"), os.getenv("ORACLE_TEST_PASSWORD")
    if not username or not password:
        pytest.fail("Authorized credentials are required through temporary environment variables.")
    with asyncio.Runner(loop_factory=create_event_loop) as runner:
        runner.run(verify(username, password))


async def verify(username, password):
    settings = Settings.from_env()
    app = create_app(settings)
    observer, _ = await OracleGateway(settings).connect(username, password)
    prefix = "ODM_FP_" + uuid.uuid4().hex[:12].upper()
    table, procedure, function, package, index, expression, iot = [
        prefix + s for s in ("_T", "_P", "_F", "_PK", "_IX", "_FX", "_IOT")
    ]
    owned = False
    try:
        with observer.cursor() as cursor:
            await cursor.execute(
                "SELECT COUNT(*) FROM user_objects "
                "WHERE SUBSTR(object_name,1,:prefix_length) = :prefix",
                {"prefix_length": len(prefix), "prefix": prefix},
            )
            assert (await cursor.fetchone())[0] == 0, "Disposable name collision."
        owned = True
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                client.headers["Origin"] = settings.allowed_origins[0]
                login = await client.post(
                    "/api/auth/login", json={"username": username, "password": password}
                )
                assert login.status_code == 200, "Live authentication failed."
                token = login.json()["csrf_token"]
                client.headers.update({"X-CSRF-Token": token, "X-Session-Token": token})

                async def execute(sql):
                    response = await client.post(
                        "/api/sql/execute", json={"sql": sql, "confirmed": True}
                    )
                    assert response.status_code == 200, "Live SQL API failed."
                    result = response.json()
                    assert result["completed"], [
                        r.get("error", {}).get("code") for r in result["results"]
                    ]
                    return result

                async def ddl(name, kind):
                    response = await client.get(
                        "/api/objects/ddl", params={"name": name, "kind": kind}
                    )
                    assert response.status_code == 200, (
                        f"DDL export failed for {kind}: "
                        f"{response.json().get('error', {}).get('code')}"
                    )
                    return response.json()["sql"]

                async def page(**options):
                    response = await client.post(
                        "/api/tables/browse", json={"name": table, "sort_column": "ID", **options}
                    )
                    assert response.status_code == 200, (
                        f"Browse failed: {response.json().get('error', {}).get('code')}"
                    )
                    return response.json()["preview"]

                await execute(
                    f'CREATE TABLE "{table}" (id NUMBER PRIMARY KEY, txt VARCHAR2(100), '
                    "n NUMBER, moment TIMESTAMP(9), flag VARCHAR2(1))"
                )
                await execute(f'''INSERT INTO "{table}" SELECT LEVEL,
                    CASE WHEN LEVEL=42 THEN 'literal%_value' ELSE 'row' END,
                    123456789012345678901234567890.1234,
                    TIMESTAMP '2026-12-12 10:30:20.123456',
                    CASE WHEN LEVEL=42 THEN NULL ELSE 'X' END FROM dual CONNECT BY LEVEL<=205;
                    COMMIT;''')
                first, second, last = (
                    await page(limit=50),
                    await page(limit=50, offset=50),
                    await page(limit=50, offset=200),
                )
                assert [r[0] for r in first["rows"]] == [str(i) for i in range(1, 51)]
                assert [r[0] for r in second["rows"]] == [str(i) for i in range(51, 101)]
                assert len(last["rows"]) == 5 and not last["has_more"]
                assert len((await page())["rows"]) == 200
                selected = await page(
                    filters=[
                        {"column": "TXT", "operator": "contains", "value": "%_"},
                        {
                            "column": "N",
                            "operator": "eq",
                            "value": "123456789012345678901234567890.1234",
                        },
                        {
                            "column": "MOMENT",
                            "operator": "eq",
                            "value": "2026-12-12T10:30:20.123456",
                        },
                    ]
                )
                assert [r[0] for r in selected["rows"]] == ["42"]
                assert [
                    r[0]
                    for r in (await page(filters=[{"column": "FLAG", "operator": "is_null"}]))[
                        "rows"
                    ]
                ] == ["42"]
                assert [
                    r[0]
                    for r in (
                        await page(
                            filters=[
                                {"column": "ID", "operator": "gte", "value": "51"},
                                {"column": "ID", "operator": "lte", "value": "53"},
                            ],
                            direction="DESC",
                        )
                    )["rows"]
                ] == ["53", "52", "51"]
                await execute(
                    f'CREATE TABLE "{iot}" (id NUMBER PRIMARY KEY, label VARCHAR2(20)) '
                    "ORGANIZATION INDEX"
                )
                await execute(
                    f"INSERT INTO \"{iot}\" VALUES (2,'two'); "
                    f"INSERT INTO \"{iot}\" VALUES (1,'one'); COMMIT;"
                )
                iot_page = await page(name=iot, sort_column=None)
                assert [r[0] for r in iot_page["rows"]] == ["1", "2"]

                definitions = [
                    (
                        procedure,
                        "PROCEDURE",
                        f'CREATE PROCEDURE "{procedure}" (p IN NUMBER) '
                        "AUTHID CURRENT_USER AS BEGIN NULL; END;",
                    ),
                    (
                        function,
                        "FUNCTION",
                        f'CREATE FUNCTION "{function}" RETURN NUMBER '
                        "AUTHID CURRENT_USER AS BEGIN RETURN 17; END;",
                    ),
                    (
                        package,
                        "PACKAGE",
                        f'CREATE PACKAGE "{package}" AUTHID CURRENT_USER AS '
                        "FUNCTION value_for RETURN NUMBER; END;",
                    ),
                    (
                        package,
                        "PACKAGE BODY",
                        f'CREATE PACKAGE BODY "{package}" AS FUNCTION value_for '
                        "RETURN NUMBER IS BEGIN RETURN 23; END; END;",
                    ),
                ]
                for _, _, sql in definitions:
                    await execute(sql)
                exported = [(name, kind, await ddl(name, kind)) for name, kind, _ in definitions]
                for name, kind in [
                    (procedure, "PROCEDURE"),
                    (function, "FUNCTION"),
                    (package, "PACKAGE"),
                ]:
                    await execute(f'DROP {kind} "{name}"')
                for name, kind, sql in exported:
                    await execute(sql)
                    assert (await ddl(name, kind)).startswith("CREATE OR REPLACE")
                values = await execute(f'SELECT "{function}"(), "{package}".value_for() FROM dual')
                assert values["results"][0]["preview"]["rows"] == [["17", "23"]]
                await execute(f'CREATE INDEX "{index}" ON "{table}" (txt,n) INVISIBLE')
                creation = await ddl(index, "INDEX")
                await execute(f'DROP INDEX "{index}"')
                await execute(creation)
                assert await ddl(index, "INDEX") == creation
                await execute(f'CREATE INDEX "{expression}" ON "{table}" (UPPER(txt))')
                rejected = await client.get(
                    "/api/objects/ddl", params={"name": expression, "kind": "INDEX"}
                )
                assert (
                    rejected.status_code == 422
                    and rejected.json()["error"]["code"] == "unsupported_ddl"
                )
                assert (await client.post("/api/auth/logout", json={})).status_code == 200
    finally:
        try:
            if owned:
                for kind, name in [
                    ("PROCEDURE", procedure),
                    ("FUNCTION", function),
                    ("PACKAGE", package),
                    ("TABLE", iot),
                    ("TABLE", table),
                ]:
                    try:
                        with observer.cursor() as cursor:
                            await cursor.execute(
                                f'DROP {kind} "{name}"' + (" PURGE" if kind == "TABLE" else "")
                            )
                    except oracledb.Error as exc:
                        if getattr(exc.args[0], "full_code", "") not in {"ORA-00942", "ORA-04043"}:
                            raise AssertionError(f"Disposable cleanup failed: {name}") from None
                with observer.cursor() as cursor:
                    await cursor.execute(
                        "SELECT COUNT(*) FROM user_objects "
                        "WHERE SUBSTR(object_name,1,:prefix_length)=:prefix",
                        {"prefix_length": len(prefix), "prefix": prefix},
                    )
                    assert (await cursor.fetchone())[0] == 0, "Disposable cleanup incomplete."
        finally:
            await close_connection(observer)
