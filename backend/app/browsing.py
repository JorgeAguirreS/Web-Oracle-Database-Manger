"""Bounded table pages with metadata-validated identifiers and typed, bound filters."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import AppError
from .tables import (
    CELL_LIMIT,
    MAX_COLUMNS,
    TableRepository,
    projection,
    quote_identifier,
    serialize_cell,
)

MAX_OFFSET = 10000
TEXT_TYPES = {"CHAR", "NCHAR", "VARCHAR2", "NVARCHAR2"}
COMPARISONS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


class RowFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str = Field(min_length=1, max_length=128)
    operator: Literal[
        "eq", "ne", "lt", "lte", "gt", "gte", "contains", "starts_with", "is_null", "is_not_null"
    ]
    value: str | None = Field(default=None, max_length=500)
    case_sensitive: bool = False


class BrowseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)
    limit: Literal[50, 100, 200] = 200
    filters: list[RowFilter] = Field(default_factory=list, max_length=3)
    sort_column: str | None = Field(default=None, min_length=1, max_length=128)
    direction: Literal["ASC", "DESC"] = "ASC"


def filter_type(column):
    if column["type_owner"]:
        return None
    kind = column["data_type"]
    if kind in TEXT_TYPES:
        return "text"
    if kind in {"NUMBER", "FLOAT"}:
        return "number"
    if kind == "DATE" or re.fullmatch(r"TIMESTAMP\([0-9]\)", kind):
        return "datetime"
    return None


def invalid_filter(message):
    raise AppError(422, "invalid_filter", message)


def predicate(item, columns, index):
    column = columns.get(item.column)
    kind = filter_type(column) if column else None
    if not kind:
        invalid_filter(
            "Choose a visible text, NUMBER, DATE or timestamp column without a time zone."
        )
    identifier = quote_identifier(column["name"])
    if item.operator in {"is_null", "is_not_null"}:
        return identifier + (" IS NULL" if item.operator == "is_null" else " IS NOT NULL"), {}
    value = item.value
    if value is None or value == "":
        invalid_filter(
            "Enter a filter value, or use Is NULL / Is not NULL for Oracle empty values."
        )
    bind = f"filter_{index}"
    if kind == "text":
        if not item.case_sensitive:
            identifier = f"UPPER({identifier})"
        operand = f":{bind}" if item.case_sensitive else f"UPPER(:{bind})"
        if item.operator in {"contains", "starts_with"}:
            value = value.replace("~", "~~").replace("%", "~%").replace("_", "~_") + "%"
            if item.operator == "contains":
                value = "%" + value
            return f"{identifier} LIKE {operand} ESCAPE '~'", {bind: value}
    else:
        if item.operator not in COMPARISONS:
            invalid_filter("Contains and Starts with apply only to text columns.")
        if kind == "number":
            try:
                if not re.fullmatch(
                    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value
                ):
                    raise ValueError()
                value = Decimal(value)
                if (
                    not value.is_finite()
                    or len(value.as_tuple().digits) > 38
                    or (value and not -130 <= value.adjusted() <= 125)
                ):
                    raise ValueError()
            except (ValueError, InvalidOperation):
                invalid_filter(
                    "Enter an Oracle number with at most 38 significant digits, "
                    "using a decimal point."
                )
        else:
            try:
                if not re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?)?",
                    value,
                ):
                    raise ValueError()
                value = datetime.fromisoformat(value)
                if column["data_type"] == "DATE" and value.microsecond:
                    raise ValueError()
            except ValueError:
                invalid_filter(
                    "Use YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS "
                    "(up to 6 fractional digits for timestamps)."
                )
        operand = f":{bind}"
        if kind == "datetime":
            if column["data_type"] == "DATE":
                value = value.strftime("%Y-%m-%dT%H:%M:%S")
                operand = f"TO_DATE(:{bind}, 'FXYYYY-MM-DD\"T\"HH24:MI:SS')"
            else:
                value = value.strftime("%Y-%m-%dT%H:%M:%S.%f")
                operand = f"TO_TIMESTAMP(:{bind}, 'FXYYYY-MM-DD\"T\"HH24:MI:SS.FF6')"
    return f"{identifier} {COMPARISONS[item.operator]} {operand}", {bind: value}


async def browse_table(connection, schema, body):
    repository = TableRepository()
    name, columns = await repository.columns(connection, body.name)
    known = {column["name"]: column for column in columns}
    with connection.cursor() as cursor:
        await cursor.execute(
            "SELECT iot_type, (SELECT COUNT(*) FROM user_external_tables e "
            "WHERE e.table_name = t.table_name) FROM user_tables t WHERE table_name = :name",
            {"name": name},
        )
        table = await cursor.fetchone()
        if table is None:
            raise AppError(409, "table_changed", "The table changed. Refresh the table list.")
        order = ["browse_row.ROWID"]
        if table[0]:
            await cursor.execute(
                "SELECT cc.column_name FROM user_constraints c JOIN user_cons_columns cc "
                "ON cc.constraint_name = c.constraint_name AND cc.table_name = c.table_name "
                "WHERE c.table_name = :name AND c.constraint_type = 'P' "
                "AND c.status = 'ENABLED' ORDER BY cc.position",
                {"name": name},
            )
            order = [
                "browse_row." + quote_identifier(row[0])
                for row in await cursor.fetchall()
                if row[0] in known
            ]
    if table[1] or not order:
        if body.offset or body.filters or body.sort_column:
            raise AppError(
                422,
                "unsupported_browse",
                "This table supports the initial preview only. "
                "Use the SQL editor for custom queries.",
            )
        result = await repository.preview(connection, schema, name, columns)
        result["preview"].update(
            paging_supported=False, offset=0, ordering="Initial preview only", max_offset=MAX_OFFSET
        )
        return result
    conditions, binds = [], {"page_offset": body.offset, "row_limit": body.limit + 1}
    for index, item in enumerate(body.filters):
        condition, values = predicate(item, known, index)
        conditions.append(condition)
        binds.update(values)
    if body.sort_column:
        column = known.get(body.sort_column)
        if not column or not filter_type(column):
            invalid_filter("Choose a supported visible column for sorting.")
        order.insert(
            0, f"browse_row.{quote_identifier(column['name'])} {body.direction} NULLS LAST"
        )
    visible = columns[:MAX_COLUMNS]
    projections = [projection(column) for column in visible]
    fields = ", ".join(
        f"{expr} AS {quote_identifier(col['name'])}"
        for col, (expr, _) in zip(visible, projections, strict=True)
    )
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    sql = (
        f"SELECT {fields} FROM {quote_identifier(schema)}.{quote_identifier(name)} "
        f"browse_row{where} "
        + "ORDER BY "
        + ", ".join(order)
        + " OFFSET :page_offset ROWS FETCH NEXT :row_limit ROWS ONLY"
    )
    with connection.cursor() as cursor:
        cursor.arraysize = 25
        cursor.prefetchrows = 0
        await cursor.execute(sql, binds, fetch_decimals=True)
        rows = await cursor.fetchmany(body.limit + 1)
    return {
        "table": name,
        "columns": [{**col, "filter_type": filter_type(col)} for col in columns],
        "preview": {
            "columns": [col["name"] for col in visible],
            "rows": [
                [
                    serialize_cell(value, supported, col["data_type"])
                    for value, col, (_, supported) in zip(row, visible, projections, strict=True)
                ]
                for row in rows[: body.limit]
            ],
            "limit": body.limit,
            "offset": body.offset,
            "has_more": len(rows) > body.limit,
            "paging_supported": True,
            "max_offset": MAX_OFFSET,
            "ordering": "Column order with a unique tie-breaker"
            if body.sort_column
            else ("Primary key order" if table[0] else "Physical row order"),
            "omitted_columns": max(0, len(columns) - MAX_COLUMNS),
            "cell_limit": CELL_LIMIT,
        },
    }
