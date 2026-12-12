import pytest
from conftest import FakeConnection

from app.errors import AppError
from app.objects import DDL_LIMIT, ObjectRepository


def source_connection(source, status="VALID"):
    return FakeConnection([[(status, "Y", "NONE", "N")], [(1, source, len(source))]])


@pytest.mark.parametrize(
    "kind,source",
    [
        ("PROCEDURE", 'PROCEDURE "Mixed" AS BEGIN NULL; END;'),
        ("FUNCTION", 'FUNCTION "Mixed" RETURN NUMBER AUTHID CURRENT_USER AS BEGIN RETURN 1; END;'),
        ("PACKAGE", 'PACKAGE "Mixed" AUTHID CURRENT_USER AS PROCEDURE p; END;'),
        ("PACKAGE BODY", 'PACKAGE BODY "Mixed" AS PROCEDURE p IS BEGIN NULL; END; END;'),
    ],
)
async def test_source_preserves_body_and_qualifies_verified_identity(kind, source):
    connection = source_connection(source)
    result = await ObjectRepository().ddl(connection, 'Owner"Name', "Mixed", kind)
    assert result["sql"].startswith("CREATE OR REPLACE EDITIONABLE " + kind)
    assert '"Owner""Name"."Mixed"' in result["sql"] and result["sql"].endswith(";\n/\n")
    assert source.split('"Mixed"')[1] in result["sql"]
    assert connection.executions[-1][1]["size_limit"] == DDL_LIMIT


async def test_qualified_source_can_be_exported_again_after_recreation():
    result = await ObjectRepository().ddl(
        source_connection('PROCEDURE "S"."P" AS BEGIN NULL; END;'), "S", "P", "PROCEDURE"
    )
    assert result["sql"].count('"S"."P"') == 1


@pytest.mark.parametrize(
    "source",
    [
        "PROCEDURE P wrapped opaque",
        "PROCEDURE P AS LANGUAGE JAVA NAME 'x';",
        "PROCEDURE P AS BEGIN $IF $$setting $THEN NULL; $END END;",
        "PROCEDURE OTHER AS BEGIN NULL; END;",
    ],
)
async def test_unreliable_source_is_explicitly_rejected(source):
    with pytest.raises(AppError) as exc:
        await ObjectRepository().ddl(source_connection(source), "S", "P", "PROCEDURE")
    assert exc.value.code == "unsupported_ddl"


async def test_oversized_or_invalid_source_is_not_returned_partially():
    connection = FakeConnection([[("VALID", "Y", "NONE", "N")], [(1, None, DDL_LIMIT + 1)]])
    with pytest.raises(AppError, match="bounded export"):
        await ObjectRepository().ddl(connection, "S", "P", "PROCEDURE")
    with pytest.raises(AppError, match="valid, local"):
        await ObjectRepository().ddl(source_connection("unused", "INVALID"), "S", "P", "PROCEDURE")


def index_properties(**changes):
    values = [
        "IX",
        "NORMAL",
        "S",
        'Table"Name',
        "UNIQUE",
        "NO",
        "N",
        "N",
        "NO",
        "VALID",
        "INVISIBLE",
        0,
    ]
    for key, value in changes.items():
        values[int(key)] = value
    return tuple(values)


async def test_index_preserves_order_uniqueness_visibility_and_quotes():
    connection = FakeConnection(
        [[index_properties()], [('B"C', "ASC", "NO", "NO"), ("A", "ASC", "NO", "NO")]]
    )
    result = await ObjectRepository().ddl(connection, "S", "IX", "INDEX")
    assert "FROM all_ind_columns" in connection.executions[-1][0]
    assert "c.index_owner = USER" in connection.executions[-1][0]
    assert (
        result["sql"]
        == 'CREATE UNIQUE INDEX "S"."IX" ON "S"."Table""Name" ("B""C", "A") INVISIBLE;\n'
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"1": "FUNCTION-BASED NORMAL"},
        {"1": "BITMAP"},
        {"5": "YES"},
        {"6": "Y"},
        {"9": "UNUSABLE"},
        {"11": 1},
    ],
)
async def test_special_or_constraint_indexes_are_rejected(changes):
    with pytest.raises(AppError, match="ordinary B-tree"):
        await ObjectRepository().ddl(
            FakeConnection([[index_properties(**changes)]]), "S", "IX", "INDEX"
        )


@pytest.mark.parametrize("kind", ["SEQUENCE", "TRIGGER", "USER", "TABLESPACE"])
async def test_unimplemented_categories_fail_explicitly(kind):
    with pytest.raises(AppError) as exc:
        await ObjectRepository().ddl(FakeConnection(), "S", "X", kind)
    assert exc.value.code == "unsupported_ddl"
