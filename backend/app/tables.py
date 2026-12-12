from datetime import date, datetime, timedelta
from decimal import Decimal

from .errors import AppError

PREVIEW_LIMIT = 200
CELL_LIMIT = 500
MAX_COLUMNS = 64
TABLES_SQL = "SELECT table_name FROM user_tables ORDER BY table_name"
EXISTS_SQL = "SELECT table_name FROM user_tables WHERE table_name = :table_name"
COLUMNS_SQL = """
SELECT column_name, data_type, nullable, column_id, data_length,
       char_length, char_used, data_precision, data_scale, data_type_owner
FROM user_tab_columns
WHERE table_name = :table_name
ORDER BY column_id
"""
COLUMN_KEYS = (
    "name",
    "data_type",
    "nullable",
    "position",
    "byte_length",
    "char_length",
    "char_semantics",
    "precision",
    "scale",
    "type_owner",
)


def quote_identifier(name):
    """Quote a name already obtained from Oracle metadata, including case and punctuation."""
    if not isinstance(name, str) or not name or "\x00" in name or len(name.encode("utf-8")) > 128:
        raise AppError(422, "invalid_identifier", "The Oracle identifier is invalid.")
    return '"' + name.replace('"', '""') + '"'


def projection(column):
    name = quote_identifier(column["name"])
    data_type = column["data_type"]
    if column["type_owner"]:
        return "NULL", False
    if data_type in {"VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR"}:
        return f"SUBSTR({name}, 1, {CELL_LIMIT + 1})", True
    if data_type in {"CLOB", "NCLOB"}:
        # Fit SQL's 4000-byte VARCHAR2 limit even with four-byte characters.
        return f"DBMS_LOB.SUBSTR({name}, {CELL_LIMIT + 1}, 1)", True
    if data_type == "DATE":
        return f"TO_CHAR({name}, 'YYYY-MM-DD\"T\"HH24:MI:SS')", True
    if data_type.startswith("TIMESTAMP"):
        fmt = 'YYYY-MM-DD"T"HH24:MI:SS.FF9'
        if "WITH LOCAL TIME ZONE" in data_type:
            fmt += '"Z"'
        elif "WITH TIME ZONE" in data_type:
            fmt += "TZH:TZM"
        return f"TO_CHAR({name}, '{fmt}')", True
    if data_type in {
        "NUMBER",
        "FLOAT",
        "BINARY_FLOAT",
        "BINARY_DOUBLE",
        "ROWID",
        "UROWID",
        "BOOLEAN",
    }:
        return name, True
    if data_type.startswith("INTERVAL"):
        return f"TO_CHAR({name})", True
    if data_type == "RAW":
        return f"RAWTOHEX(UTL_RAW.SUBSTR({name}, 1, {CELL_LIMIT // 2 + 1}))", True
    # Never ask the driver to materialize LONG, BLOB, BFILE, JSON, VECTOR, or object types.
    return "NULL", False


def serialize_cell(value, supported, data_type):
    if not supported:
        return {"kind": "unsupported", "data_type": data_type}
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, str | int | float | Decimal | timedelta):
        text = str(value)
        if len(text) > CELL_LIMIT:
            return {"kind": "truncated", "text": text[:CELL_LIMIT]}
        return text
    # Do not call arbitrary driver objects' repr(), read(), or conversion methods.
    return {"kind": "unsupported", "data_type": data_type}


class TableRepository:
    async def list_tables(self, connection):
        with connection.cursor() as cursor:
            await cursor.execute(TABLES_SQL)
            return {"tables": [row[0] for row in await cursor.fetchall()]}

    async def columns(self, connection, table_name):
        with connection.cursor() as cursor:
            await cursor.execute(EXISTS_SQL, {"table_name": table_name})
            row = await cursor.fetchone()
            if row is None:
                raise AppError(
                    404,
                    "table_not_found",
                    "This table is no longer available. Refresh the table list.",
                )
            # Only the value returned by Oracle can become an SQL identifier.
            trusted_name = row[0]
            await cursor.execute(COLUMNS_SQL, {"table_name": trusted_name})
            columns = [
                dict(zip(COLUMN_KEYS, item, strict=True)) for item in await cursor.fetchall()
            ]
            for column in columns:
                column["nullable"] = column["nullable"] == "Y"
            return trusted_name, columns

    async def inspect(self, connection, schema, table_name):
        trusted_name, columns = await self.columns(connection, table_name)
        return await self.preview(connection, schema, trusted_name, columns)

    async def preview(self, connection, schema, trusted_name, columns):
        if not columns:
            raise AppError(
                409, "table_changed", "The table structure changed. Refresh and try again."
            )
        visible = columns[:MAX_COLUMNS]
        projections = [projection(column) for column in visible]
        fields = ", ".join(
            f"{expression} AS {quote_identifier(column['name'])}"
            for column, (expression, _) in zip(visible, projections, strict=True)
        )
        # Both schema and names originate in verified session/dictionary metadata.
        sql = (
            f"SELECT {fields} FROM {quote_identifier(schema)}.{quote_identifier(trusted_name)} "
            "WHERE ROWNUM <= :row_limit"
        )
        with connection.cursor() as cursor:
            cursor.arraysize = 25
            cursor.prefetchrows = 0
            await cursor.execute(sql, {"row_limit": PREVIEW_LIMIT + 1}, fetch_decimals=True)
            rows = await cursor.fetchmany(PREVIEW_LIMIT + 1)
        values = [
            [
                serialize_cell(value, supported, column["data_type"])
                for value, column, (_, supported) in zip(row, visible, projections, strict=True)
            ]
            for row in rows[:PREVIEW_LIMIT]
        ]
        return {
            "table": trusted_name,
            "columns": columns,
            "preview": {
                "columns": [column["name"] for column in visible],
                "rows": values,
                "limit": PREVIEW_LIMIT,
                "has_more": len(rows) > PREVIEW_LIMIT,
                "omitted_columns": max(0, len(columns) - MAX_COLUMNS),
                "cell_limit": CELL_LIMIT,
            },
        }
