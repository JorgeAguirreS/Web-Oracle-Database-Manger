"""Logical TABLE/VIEW DDL from documented Oracle dictionary views.

This is not a physical backup: storage, grants, triggers and independent indexes
are separate objects. Unsupported table features fail explicitly rather than
silently producing a lossy reconstruction. No DBMS_METADATA approval is assumed.
"""

import re

from .errors import AppError
from .sql import tokens
from .tables import quote_identifier

DDL_LIMIT = 262144
OBJECTS_SQL = """
SELECT object_name, object_type FROM user_objects
WHERE object_type IN ('TABLE', 'VIEW') AND generated = 'N'
ORDER BY object_type, object_name
"""
TABLE_SQL = """
SELECT table_name, temporary, partitioned, iot_type, cluster_name, nested, secondary,
       (SELECT COUNT(*) FROM user_external_tables e WHERE e.table_name = t.table_name),
       (SELECT COUNT(*) FROM user_object_tables o WHERE o.table_name = t.table_name),
       (SELECT COUNT(*) FROM user_mviews m WHERE m.mview_name = t.table_name)
FROM user_tables t WHERE table_name = :name
"""
COLUMN_SQL = """
SELECT column_name, data_type, data_type_owner, data_length, char_length, char_used,
       data_precision, data_scale, nullable, default_length, hidden_column,
       virtual_column, identity_column, default_on_null
FROM user_tab_cols WHERE table_name = :name AND user_generated = 'YES'
ORDER BY internal_column_id
"""
DEFAULT_SQL = "SELECT column_name, data_default FROM user_tab_columns WHERE table_name = :name"
CONSTRAINT_SQL = """
SELECT constraint_name, constraint_type, search_condition_vc, r_owner, r_constraint_name,
       delete_rule, status, deferrable, deferred, validated, rely, generated
FROM user_constraints WHERE table_name = :name ORDER BY constraint_type, constraint_name
"""
CONSTRAINT_COLUMNS_SQL = """
SELECT constraint_name, column_name, position FROM user_cons_columns
WHERE table_name = :name ORDER BY constraint_name, position
"""
REFERENCES_SQL = """
SELECT c.constraint_name, r.owner, r.table_name, rc.column_name, rc.position
FROM user_constraints c JOIN all_constraints r
  ON r.owner = c.r_owner AND r.constraint_name = c.r_constraint_name
JOIN all_cons_columns rc ON rc.owner = r.owner AND rc.constraint_name = r.constraint_name
WHERE c.table_name = :name AND c.constraint_type = 'R'
ORDER BY c.constraint_name, rc.position
"""
VIEW_SQL = """
SELECT view_name, text_length, editioning_view, view_type_owner, bequeath
FROM user_views WHERE view_name = :name
"""


def unsupported(message):
    raise AppError(422, "unsupported_ddl", message)


def column_type(column):
    _, kind, owner, length, char_length, char_used, precision, scale, *_ = column
    if owner:
        unsupported("Object and user-defined column types require a separate DDL generator.")
    if kind in {"VARCHAR2", "CHAR"}:
        size = char_length if char_used == "C" else length
        semantics = "CHAR" if char_used == "C" else "BYTE"
        return f"{kind}({size} {semantics})"
    if kind in {"NVARCHAR2", "NCHAR"}:
        return f"{kind}({char_length})"
    if kind == "NUMBER":
        if precision is None and scale is None:
            return kind
        digits = precision if precision is not None else "*"
        return f"NUMBER({digits}{',' + str(scale) if scale is not None else ''})"
    if kind == "FLOAT":
        return f"FLOAT({precision or 126})"
    if kind == "RAW":
        return f"RAW({length})"
    if kind in {"DATE", "CLOB", "NCLOB", "BLOB", "BINARY_FLOAT", "BINARY_DOUBLE", "BOOLEAN"}:
        return kind
    if re.fullmatch(r"TIMESTAMP\([0-9]\)( WITH (LOCAL )?TIME ZONE)?", kind):
        return kind
    if re.fullmatch(r"INTERVAL (YEAR\([0-9]\) TO MONTH|DAY\([0-9]\) TO SECOND\([0-9]\))", kind):
        return kind
    unsupported("This column type is not supported by the logical table DDL generator.")


async def rows(connection, sql, name, limit=1000):
    with connection.cursor() as cursor:
        cursor.arraysize = 25
        cursor.prefetchrows = 0
        await cursor.execute(sql, {"name": name})
        result = await cursor.fetchmany(limit + 1)
    if len(result) > limit:
        unsupported("This definition exceeds the bounded metadata export size.")
    return result


class ObjectRepository:
    async def list_objects(self, connection):
        with connection.cursor() as cursor:
            await cursor.execute(OBJECTS_SQL)
            return {
                "objects": [{"name": name, "kind": kind} for name, kind in await cursor.fetchall()]
            }

    async def ddl(self, connection, schema, name, kind):
        sql = await (
            self.table_ddl(connection, schema, name)
            if kind == "TABLE"
            else self.view_ddl(connection, schema, name)
        )
        if len(sql) > DDL_LIMIT:
            unsupported("This object definition exceeds the 256 KiB DDL export limit.")
        return {
            "name": name,
            "kind": kind,
            "sql": sql,
            "source": "Oracle dictionary views",
            "notes": [
                "Logical creation DDL for this table or view, including its constraints.",
                "Storage settings, data, grants, triggers and independent indexes are excluded. "
                "This is not a database backup.",
                "Referenced tables must exist before foreign keys can be recreated. "
                "Review names before executing exported SQL.",
            ],
        }

    async def table_ddl(self, connection, schema, name):
        tables = await rows(connection, TABLE_SQL, name)
        if not tables:
            raise AppError(404, "object_not_found", "This table no longer exists in your schema.")
        table = tables[0]
        if (
            table[1] != "N"
            or table[2] != "NO"
            or table[3]
            or table[4]
            or table[5] != "NO"
            or table[6] != "N"
            or any(table[7:])
        ):
            unsupported(
                "DDL export supports ordinary permanent heap tables, not partitioned, temporary, "
                "clustered, object, external, nested or materialized tables."
            )
        columns = await rows(connection, COLUMN_SQL, name)
        if not columns or any(c[10:14] != ("NO", "NO", "NO", "NO") for c in columns):
            unsupported(
                "Hidden, virtual, identity and DEFAULT ON NULL columns "
                "need a specialized DDL generator."
            )
        if any((c[9] or 0) > 65536 for c in columns):
            unsupported("A column default exceeds the supported export size.")
        defaults = dict(await rows(connection, DEFAULT_SQL, name))
        constraints = await rows(connection, CONSTRAINT_SQL, name)
        column_rows = await rows(connection, CONSTRAINT_COLUMNS_SQL, name)
        references = await rows(connection, REFERENCES_SQL, name)
        fields = []
        # NOT NULL is reconstructed as a named column constraint, preserving nullability.
        not_null = {}
        remaining = []
        for c in constraints:
            condition = (c[2] or "").strip()
            match = next(
                (col for col in columns if condition == f"{quote_identifier(col[0])} IS NOT NULL"),
                None,
            )
            if (
                c[1] == "C"
                and match
                and c[6] == "ENABLED"
                and c[9] == "VALIDATED"
                and match[0] not in not_null
            ):
                not_null.setdefault(match[0], c)
            else:
                remaining.append(c)
        for column in columns:
            col_name = column[0]
            definition = f"  {quote_identifier(col_name)} {column_type(column)}"
            default = defaults.get(col_name)
            if default is not None:
                definition += " DEFAULT " + default.strip()
            if col_name in not_null:
                definition += f" CONSTRAINT {quote_identifier(not_null[col_name][0])} NOT NULL"
            elif column[8] == "N":
                definition += " NOT NULL"
            fields.append(definition)
        for c in remaining:
            constraint_name, constraint_type, condition = c[:3]
            names = [quote_identifier(col) for con, col, _ in column_rows if con == constraint_name]
            definition = "  CONSTRAINT " + quote_identifier(constraint_name) + " "
            if constraint_type in {"P", "U"}:
                definition += (
                    ("PRIMARY KEY" if constraint_type == "P" else "UNIQUE")
                    + " ("
                    + ", ".join(names)
                    + ")"
                )
            elif constraint_type == "C":
                if not condition or len(condition) >= 4000:
                    unsupported("A check constraint cannot be exported without truncation.")
                definition += f"CHECK ({condition})"
            elif constraint_type == "R":
                refs = [r for r in references if r[0] == constraint_name]
                if not refs:
                    unsupported("Referenced constraint metadata is not visible to this account.")
                target = quote_identifier(refs[0][1]) + "." + quote_identifier(refs[0][2])
                definition += "FOREIGN KEY (" + ", ".join(names) + ") REFERENCES " + target
                definition += " (" + ", ".join(quote_identifier(r[3]) for r in refs) + ")"
                if c[5] in {"CASCADE", "SET NULL"}:
                    definition += " ON DELETE " + c[5]
            else:
                unsupported("This constraint type requires a separate DDL generator.")
            if c[7] == "DEFERRABLE":
                definition += " DEFERRABLE INITIALLY " + (
                    "DEFERRED" if c[8] == "DEFERRED" else "IMMEDIATE"
                )
            if c[10] == "RELY":
                definition += " RELY"
            definition += " ENABLE" if c[6] == "ENABLED" else " DISABLE"
            definition += " VALIDATE" if c[9] == "VALIDATED" else " NOVALIDATE"
            fields.append(definition)
        target = quote_identifier(schema) + "." + quote_identifier(table[0])
        return f"CREATE TABLE {target} (\n" + ",\n".join(fields) + "\n);\n"

    async def view_ddl(self, connection, schema, name):
        views = await rows(connection, VIEW_SQL, name)
        if not views:
            raise AppError(404, "object_not_found", "This view no longer exists in your schema.")
        view = views[0]
        if view[1] > DDL_LIMIT or view[2] == "Y" or view[3]:
            unsupported("Editioning, object and oversized views require a separate DDL generator.")
        definitions = await rows(
            connection, "SELECT text FROM user_views WHERE view_name = :name", name
        )
        columns = await rows(
            connection,
            "SELECT column_name FROM user_tab_columns WHERE table_name = :name ORDER BY column_id",
            name,
        )
        constraints = await rows(connection, CONSTRAINT_SQL, name)
        text = definitions[0][0].strip().rstrip(";")
        # USER_VIEWS.TEXT can already include the restriction. Rebuild it once
        # from constraint metadata, retaining its actual name rather than duplicating it.
        parts = tokens(text)
        for i in range(len(parts) - 2):
            if [p.text for p in parts[i : i + 3]] in (
                ["WITH", "READ", "ONLY"],
                ["WITH", "CHECK", "OPTION"],
            ):
                text = text[: parts[i].start].rstrip()
                break
        target = quote_identifier(schema) + "." + quote_identifier(view[0])
        aliases = ", ".join(quote_identifier(c[0]) for c in columns)
        bequeath = " BEQUEATH CURRENT_USER" if view[4] == "CURRENT_USER" else ""
        suffix = ""
        for c in constraints:
            if c[1] in {"V", "O"}:
                suffix += "\nWITH " + ("CHECK OPTION" if c[1] == "V" else "READ ONLY")
                suffix += " CONSTRAINT " + quote_identifier(c[0])
            else:
                unsupported("This view has constraints requiring a specialized generator.")
        return f"CREATE VIEW {target} ({aliases}){bequeath} AS\n{text}{suffix};\n"
