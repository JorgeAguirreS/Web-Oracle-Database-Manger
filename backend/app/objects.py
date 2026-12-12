"""Logical object DDL from documented Oracle dictionary views.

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
WHERE object_type IN ('TABLE', 'VIEW', 'PROCEDURE', 'FUNCTION', 'PACKAGE', 'PACKAGE BODY', 'INDEX')
AND generated = 'N' AND subobject_name IS NULL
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
        if kind in {"TABLE", "VIEW"}:
            sql = await (
                self.table_ddl(connection, schema, name)
                if kind == "TABLE"
                else self.view_ddl(connection, schema, name)
            )
            notes = [
                "Logical creation DDL for this table or view, including its constraints.",
                "Storage settings, data, grants, triggers and independent indexes are excluded. "
                "This is not a database backup.",
                "Referenced tables must exist before foreign keys can be recreated. "
                "Review names before executing exported SQL.",
            ]
        elif kind in {"PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY"}:
            sql = await self.source_ddl(connection, schema, name, kind)
            notes = [
                "Stored PL/SQL source and editionability are preserved. CREATE OR REPLACE can "
                "replace an existing object; review before execution.",
                "Export a package specification and body separately; execute the specification "
                "first. Referenced objects must exist.",
                "Grants, compiler settings and runtime state are not exported. Conditional "
                "compilation, wrapped/external source and invalid objects are unsupported.",
            ]
        elif kind == "INDEX":
            sql = await self.index_ddl(connection, schema, name)
            notes = [
                "Logical DDL for an independent, ordinary B-tree index: table, ordered columns, "
                "uniqueness and visibility.",
                "Physical storage, compression, parallelism, logging and statistics are not "
                "reconstructed. The target table must already exist.",
                "Constraint-backed, generated, function-based, descending, partitioned, bitmap, "
                "reverse, domain and specialized indexes are unsupported.",
            ]
        else:
            unsupported("DDL generation is not supported for this object type.")
        if len(sql.encode("utf-8")) > DDL_LIMIT:
            unsupported("This object definition exceeds the 256 KiB DDL export limit.")
        return {
            "name": name,
            "kind": kind,
            "sql": sql,
            "source": "Oracle dictionary views",
            "notes": notes,
        }

    async def source_ddl(self, connection, schema, name, kind):
        with connection.cursor() as cursor:
            binds = {"name": name, "kind": kind}
            await cursor.execute(
                "SELECT status, editionable, sharing, oracle_maintained FROM user_objects "
                "WHERE object_name = :name AND object_type = :kind",
                binds,
            )
            obj = await cursor.fetchone()
            if not obj:
                raise AppError(
                    404, "object_not_found", "This stored object no longer exists in your schema."
                )
            if obj[0] != "VALID" or obj[1] not in {"Y", "N"} or obj[2:] != ("NONE", "N"):
                unsupported(
                    "Only valid, local, user-maintained PL/SQL definitions can be exported."
                )
            cursor.arraysize = 25
            cursor.prefetchrows = 0
            # A running byte sum bounds data in Oracle even if source changes concurrently.
            await cursor.execute(
                "SELECT line, CASE WHEN source_bytes <= :size_limit THEN text END, source_bytes "
                "FROM (SELECT line, text, SUM(NVL(LENGTHB(text),0)) "
                "OVER (ORDER BY line) source_bytes "
                "FROM user_source WHERE name = :name AND type = :kind) "
                "ORDER BY line FETCH FIRST 10001 ROWS ONLY",
                {**binds, "size_limit": DDL_LIMIT},
            )
            source_rows = await cursor.fetchmany(10001)
        if (
            not source_rows
            or len(source_rows) > 10000
            or any(r[2] > DDL_LIMIT for r in source_rows)
        ):
            unsupported("The stored source is missing or exceeds the bounded export size.")
        if [int(r[0]) for r in source_rows] != list(range(1, len(source_rows) + 1)):
            unsupported("The stored source is incomplete. Refresh before exporting.")
        source = "".join(row[1] or "" for row in source_rows).strip()
        parts = tokens(source)
        words = kind.split()
        if [p.text for p in parts[: len(words)]] != words or len(parts) <= len(words) + 1:
            unsupported("This source header cannot be reconstructed reliably.")
        # Reject compilation-sensitive/opaque source rather than silently changing its meaning.
        if any(p.text in {"WRAPPED", "LANGUAGE"} and p.kind == "word" for p in parts) or any(
            p.text == "$" for p in parts
        ):
            unsupported("Wrapped, external and conditional-compilation source is not supported.")
        token = parts[len(words)]

        def identifier(part):
            original = source[part.start : part.end]
            return (
                original[1:-1].replace('""', '"') if original.startswith('"') else original.upper()
            )

        end = token.end
        actual = identifier(token)
        if parts[len(words) + 1].text == "." and len(parts) > len(words) + 2:
            if actual != schema:
                unsupported("The stored source owner differs from the verified schema.")
            token_name = parts[len(words) + 2]
            actual, end = identifier(token_name), token_name.end
        if actual != name:
            unsupported("The stored source name differs from the verified object identity.")
        target = quote_identifier(schema) + "." + quote_identifier(name)
        source = source[: token.start] + target + source[end:]
        edition = "EDITIONABLE" if obj[1] == "Y" else "NONEDITIONABLE"
        return f"CREATE OR REPLACE {edition} {source}\n/\n"

    async def index_ddl(self, connection, schema, name):
        metadata = await rows(
            connection,
            """SELECT index_name, index_type, table_owner, table_name,
            uniqueness, partitioned, generated, secondary, join_index, status, visibility,
            (SELECT COUNT(*) FROM user_constraints c WHERE c.index_name = i.index_name)
            FROM user_indexes i WHERE index_name = :name""",
            name,
        )
        if not metadata:
            raise AppError(404, "object_not_found", "This index no longer exists in your schema.")
        index = metadata[0]
        if (
            index[1] != "NORMAL"
            or index[4] not in {"UNIQUE", "NONUNIQUE"}
            or index[5:10] != ("NO", "N", "N", "NO", "VALID")
            or index[10] not in {"VISIBLE", "INVISIBLE"}
            or index[11]
        ):
            unsupported(
                "Only valid independent ordinary B-tree indexes are supported; "
                "specialized and constraint-backed indexes are excluded."
            )
        columns = await rows(
            connection,
            """SELECT c.column_name, c.descend, t.hidden_column, t.virtual_column
            FROM all_ind_columns c LEFT JOIN all_tab_cols t ON t.owner = c.table_owner
            AND t.table_name = c.table_name AND t.column_name = c.column_name
            WHERE c.index_name = :name AND c.index_owner = USER ORDER BY c.column_position""",
            name,
        )
        if not columns or any(c[1:] != ("ASC", "NO", "NO") for c in columns):
            unsupported(
                "Descending, expression, hidden/virtual or unavailable index columns "
                "are unsupported."
            )
        target = quote_identifier(schema) + "." + quote_identifier(index[0])
        table = quote_identifier(index[2]) + "." + quote_identifier(index[3])
        unique = "UNIQUE " if index[4] == "UNIQUE" else ""
        fields = ", ".join(quote_identifier(c[0]) for c in columns)
        return f"CREATE {unique}INDEX {target} ON {table} ({fields}) {index[10]};\n"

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
