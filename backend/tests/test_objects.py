import pytest
from conftest import FakeConnection

from app.errors import AppError
from app.object_models import ColumnDefinition, TableDefinition, ViewDefinition
from app.objects import ObjectRepository, column_type


def column(name="ID", kind="NUMBER", **overrides):
    values = [name, kind, None, 22, 0, None, 10, 0, "N", None, "NO", "NO", "NO", "NO"]
    for index, value in overrides.items():
        values[int(index)] = value
    return tuple(values)


def constraint(name, kind, condition=None, **overrides):
    values = [
        name,
        kind,
        condition,
        None,
        None,
        None,
        "ENABLED",
        "NOT DEFERRABLE",
        "IMMEDIATE",
        "VALIDATED",
        None,
        "USER NAME",
    ]
    for index, value in overrides.items():
        values[int(index)] = value
    return tuple(values)


async def test_dictionary_table_ddl_preserves_defaults_keys_checks_references_and_quotes():
    connection = FakeConnection(
        [
            [('Mixed"Name', "N", "NO", None, None, "NO", "N", 0, 0, 0)],
            [
                column(),
                column("LABEL", "VARCHAR2", **{"3": 80, "4": 20, "5": "C", "8": "Y", "9": 7}),
            ],
            [("ID", None), ("LABEL", "'ready'")],
            [
                constraint("NN", "C", '"ID" IS NOT NULL'),
                constraint("ALSO_NN", "C", '"ID" IS NOT NULL'),
                constraint("PK", "P"),
                constraint("CK", "C", '"ID" > 0'),
                constraint("FK", "R", **{"5": "CASCADE", "7": "DEFERRABLE", "8": "DEFERRED"}),
            ],
            [("PK", "ID", 1), ("FK", "ID", 1)],
            [("FK", "OWNER", "PARENT", "ID", 1)],
        ]
    )
    result = await ObjectRepository().ddl(connection, "OWNER", 'Mixed"Name', "TABLE")
    sql = result["sql"]
    assert 'CREATE TABLE "OWNER"."Mixed""Name"' in sql
    assert "\"LABEL\" VARCHAR2(20 CHAR) DEFAULT 'ready'" in sql
    assert 'CONSTRAINT "NN" NOT NULL' in sql
    assert 'CONSTRAINT "ALSO_NN" CHECK ("ID" IS NOT NULL)' in sql
    assert 'CONSTRAINT "PK" PRIMARY KEY ("ID")' in sql
    assert 'CHECK ("ID" > 0)' in sql
    assert 'REFERENCES "OWNER"."PARENT" ("ID") ON DELETE CASCADE' in sql
    assert "DEFERRABLE INITIALLY DEFERRED" in sql
    assert all(call[1] == {"name": 'Mixed"Name'} for call in connection.executions)
    assert not any("DBMS_METADATA" in call[0] for call in connection.executions)


@pytest.mark.parametrize(
    "property_index,value",
    [(1, "Y"), (2, "YES"), (3, "IOT"), (4, "CLUSTER"), (7, 1), (8, 1), (9, 1)],
)
async def test_special_table_features_are_not_silently_lost(property_index, value):
    table = ["T", "N", "NO", None, None, "NO", "N", 0, 0, 0]
    table[property_index] = value
    with pytest.raises(AppError, match="ordinary permanent heap"):
        await ObjectRepository().table_ddl(FakeConnection([[tuple(table)]]), "OWNER", "T")


async def test_identity_columns_rejected_instead_of_lossy_export():
    connection = FakeConnection(
        [[("T", "N", "NO", None, None, "NO", "N", 0, 0, 0)], [column(**{"12": "YES"})]]
    )
    with pytest.raises(AppError, match="specialized"):
        await ObjectRepository().table_ddl(connection, "OWNER", "T")


async def test_view_ddl_uses_actual_select_and_declared_aliases():
    connection = FakeConnection(
        [[("V", 24, "N", None, "DEFINER")], [("SELECT 1 FROM dual",)], [("ALIAS",)], []]
    )
    result = await ObjectRepository().ddl(connection, "OWNER", "V", "VIEW")
    assert result["sql"] == 'CREATE VIEW "OWNER"."V" ("ALIAS") AS\nSELECT 1 FROM dual;\n'


@pytest.mark.parametrize("kind,clause", [("O", "READ ONLY"), ("V", "CHECK OPTION")])
async def test_view_restriction_already_in_dictionary_text_is_not_duplicated(kind, clause):
    source = f"SELECT 'WITH READ ONLY' FROM dual WITH {clause}"
    connection = FakeConnection(
        [
            [("V", len(source), "N", None, "DEFINER")],
            [(source,)],
            [("LABEL",)],
            [constraint("RESTRICTION", kind)],
        ]
    )
    result = await ObjectRepository().ddl(connection, "OWNER", "V", "VIEW")
    assert f'FROM dual\nWITH {clause} CONSTRAINT "RESTRICTION";' in result["sql"]
    assert "SELECT 'WITH READ ONLY'" in result["sql"]


def test_numeric_and_timestamp_types_are_faithful():
    assert column_type(column(**{"6": None, "7": None})) == "NUMBER"
    assert column_type(column(**{"6": None, "7": 3})) == "NUMBER(*,3)"
    assert column_type(column(kind="TIMESTAMP(9) WITH TIME ZONE")) == "TIMESTAMP(9) WITH TIME ZONE"


def test_visual_composite_key_and_quoted_view_text():
    definition = TableDefinition(
        kind="table",
        name="sample",
        columns=[
            ColumnDefinition(name="a", data_type="NUMBER", primary_key=True),
            ColumnDefinition(name="b", data_type="NUMBER", primary_key=True),
        ],
    )
    assert 'PRIMARY KEY ("A", "B")' in definition.sql()
    assert definition.sql().count("NOT NULL") == 2
    view = ViewDefinition(kind="view", name="v", select_sql="SELECT q'[a;b]' label FROM dual;")
    assert "q'[a;b]'" in view.sql()
