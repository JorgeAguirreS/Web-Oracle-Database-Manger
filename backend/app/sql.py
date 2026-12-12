"""Oracle script execution on the authenticated session; no elevated connection or ORM."""

import re
import time
from dataclasses import dataclass

import oracledb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import AppError
from .tables import CELL_LIMIT, MAX_COLUMNS, PREVIEW_LIMIT, serialize_cell

MAX_SQL_LENGTH = 65536
MAX_STATEMENTS = 20
RESULT_CHARACTER_BUDGET = 1_000_000
DDL_WARNING = (
    "Oracle DDL commits earlier pending changes before execution, even if the DDL fails. "
    "Successful DDL cannot be rolled back. Scripts stop at the first error; earlier work remains."
)


class SqlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)
    binds: dict[str, str | int | float | bool | None] = Field(default_factory=dict, max_length=100)
    confirmed: bool = False

    @field_validator("sql")
    @classmethod
    def validate_sql_size(cls, value):
        if len(value.encode("utf-8")) > MAX_SQL_LENGTH:
            raise AppError(
                422, "script_too_large", "SQL scripts are limited to 64 KiB of UTF-8 text."
            )
        return value

    @field_validator("binds")
    @classmethod
    def validate_binds(cls, value):
        for key, item in value.items():
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,127}", key):
                raise ValueError("Use simple Oracle bind names.")
            if isinstance(item, str) and len(item) > 4000:
                raise ValueError("Bind strings are limited to 4000 characters.")
            if isinstance(item, float) and not (-float("inf") < item < float("inf")):
                raise ValueError("Bind numbers must be finite.")
        return value


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int
    kind: str = "symbol"


def tokens(sql):
    """Lex Oracle strings, q/nq quotes, quoted names and comments without interpreting SQL."""
    result = []
    i = 0
    while i < len(sql):
        start = i
        if sql[i].isspace():
            i += 1
            continue
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = len(sql) if end < 0 else end + 1
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            if end < 0:
                raise AppError(422, "invalid_script", "An SQL comment is not closed.")
            i = end + 2
            continue
        quote_prefix = re.match(r"(?i)(?:n?q)'", sql[i:])
        if quote_prefix:
            opening = i + len(quote_prefix.group())
            if opening >= len(sql):
                raise AppError(422, "invalid_script", "An Oracle quoted string is not closed.")
            delimiter = sql[opening]
            closing = {"[": "]", "{": "}", "(": ")", "<": ">"}.get(delimiter, delimiter)
            end = sql.find(closing + "'", opening + 1)
            if delimiter.isspace() or end < 0:
                raise AppError(422, "invalid_script", "An Oracle quoted string is not closed.")
            i = end + 2
            result.append(Token("literal", start, i, "literal"))
            continue
        if sql[i] in "'\"":
            delimiter = sql[i]
            i += 1
            while i < len(sql):
                if sql[i] == delimiter:
                    i += 1
                    if i < len(sql) and sql[i] == delimiter:
                        i += 1
                        continue
                    break
                i += 1
            else:
                raise AppError(422, "invalid_script", "An SQL string or identifier is not closed.")
            result.append(Token("quoted", start, i, "literal"))
            continue
        word = re.match(r"[A-Za-z_][A-Za-z0-9_$#]*", sql[i:])
        if word:
            i += len(word.group())
            result.append(Token(word.group().upper(), start, i, "word"))
        else:
            i += 1
            result.append(Token(sql[start:i], start, i))
    return result


def is_block(parts):
    words = [part.text for part in parts if part.kind == "word"][:6]
    if words and words[0] in {"BEGIN", "DECLARE"}:
        return True
    if not words or words[0] != "CREATE":
        return False
    rest = [
        word for word in words[1:] if word not in {"OR", "REPLACE", "EDITIONABLE", "NONEDITIONABLE"}
    ]
    return bool(rest and rest[0] in {"PROCEDURE", "FUNCTION", "PACKAGE", "TRIGGER", "TYPE"})


def classify(parts):
    words = [part.text for part in parts if part.kind == "word"]
    first = words[0] if words else ""
    if first in {"SELECT", "WITH"}:
        if first == "WITH":
            depth = 0
            for part in parts[1:]:
                depth += (part.text == "(") - (part.text == ")")
                if depth == 0 and part.kind == "word":
                    if part.text in {
                        "FUNCTION",
                        "PROCEDURE",
                        "INSERT",
                        "UPDATE",
                        "DELETE",
                        "MERGE",
                    }:
                        raise AppError(
                            422, "unsupported_sql", "Use a standalone SQL or PL/SQL statement."
                        )
                    if part.text == "SELECT":
                        break
        if any(words[i : i + 2] == ["FOR", "UPDATE"] for i in range(len(words) - 1)):
            raise AppError(
                422, "unsupported_sql", "SELECT FOR UPDATE is not supported in bounded results."
            )
        return "query"
    if first in {"INSERT", "UPDATE", "DELETE", "MERGE"}:
        return "dml"
    if first in {"BEGIN", "DECLARE", "CALL"}:
        return "plsql"
    if first in {"COMMIT", "ROLLBACK", "SAVEPOINT"}:
        return "transaction"
    if first in {"CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME", "COMMENT", "GRANT", "REVOKE"}:
        if words[:2] in (["ALTER", "SESSION"], ["ALTER", "SYSTEM"]):
            raise AppError(
                422,
                "unsupported_sql",
                "Connection and server configuration are managed outside the editor.",
            )
        return "ddl"
    raise AppError(
        422,
        "unsupported_sql",
        "Use Oracle SELECT, DML, DDL, PL/SQL, COMMIT, ROLLBACK or SAVEPOINT. "
        "SQL*Plus commands are not supported.",
    )


def split_script(sql):
    all_tokens = tokens(sql)
    statements = []
    pending = []
    start = 0

    def finish(end):
        nonlocal pending, start
        if pending:
            text = sql[start:end].strip()
            statements.append(
                {
                    "sql": text,
                    "kind": classify(pending),
                    "line": sql.count("\n", 0, pending[0].start) + 1,
                }
            )
        pending = []
        start = end + 1

    for token in all_tokens:
        slash = False
        if token.text == "/":
            line_start = sql.rfind("\n", 0, token.start) + 1
            line_end = sql.find("\n", token.end)
            if line_end < 0:
                line_end = len(sql)
            slash = sql[line_start:line_end].strip() == "/"
        if slash or (token.text == ";" and not is_block(pending)):
            finish(token.start)
            start = token.end
        else:
            pending.append(token)
    finish(len(sql))
    if not statements or len(statements) > MAX_STATEMENTS:
        raise AppError(422, "invalid_script", f"Enter between 1 and {MAX_STATEMENTS} statements.")
    return statements


def prepare(sql):
    statements = split_script(sql)
    return {
        "statements": [
            {"index": i + 1, "kind": s["kind"], "line": s["line"]} for i, s in enumerate(statements)
        ],
        "requires_confirmation": any(s["kind"] != "query" for s in statements),
        "warning": DDL_WARNING,
    }


ERROR_MESSAGES = {
    "ORA-00001": "A unique or primary key value already exists.",
    "ORA-00900": "Invalid SQL statement.",
    "ORA-00904": "Invalid column or identifier. Check names and quoted case.",
    "ORA-00907": "A closing parenthesis is missing.",
    "ORA-00911": "Invalid character in SQL.",
    "ORA-00918": "A column reference is ambiguous. Use unique column aliases.",
    "ORA-00922": "Missing or invalid SQL option.",
    "ORA-00923": "FROM is missing or incorrectly placed.",
    "ORA-00928": "A SELECT keyword is missing.",
    "ORA-00933": "SQL syntax is not correctly ended.",
    "ORA-00936": "An SQL expression is missing.",
    "ORA-00942": "The table or view does not exist or is not accessible to your account.",
    "ORA-00955": "An object with that name already exists.",
    "ORA-01008": "Supply values for every bind variable.",
    "ORA-01031": "Your Oracle account lacks the required privilege.",
    "ORA-01400": "A required column cannot be NULL.",
    "ORA-01722": "A value cannot be converted to a number.",
    "ORA-02290": "A check constraint rejected the value.",
    "ORA-02291": "A referenced parent key does not exist.",
    "ORA-02292": "Related child rows prevent this operation.",
    "ORA-02449": "Foreign keys reference this key; review dependent objects before dropping it.",
    "ORA-04043": "The object does not exist.",
    "ORA-06550": "PL/SQL compilation failed. Check the block syntax and object privileges.",
    "ORA-12899": "A value is longer than the destination column allows.",
    "DPY-4010": "Supply values for every bind variable.",
    "DPY-4008": "A bind value does not match a placeholder in the statement.",
}
FATAL_CODES = {
    "ORA-01013",
    "DPY-4024",
    "DPY-1001",
    "DPY-4011",
    "ORA-03113",
    "ORA-03114",
    "ORA-03135",
    "ORA-01012",
    "ORA-02396",
}


def statement_error(exc):
    detail = exc.args[0] if exc.args else None
    code = getattr(detail, "full_code", "")
    if code in FATAL_CODES or not re.fullmatch(r"(?:ORA|DPY)-\d+", code):
        raise exc
    return {
        "code": code,
        "message": ERROR_MESSAGES.get(
            code,
            "Oracle rejected this statement. Check the error code in the Oracle documentation.",
        ),
        "offset": max(0, int(getattr(detail, "offset", 0) or 0)),
    }


async def query_result(cursor, budget):
    description = cursor.description
    if len(description) > MAX_COLUMNS:
        raise AppError(422, "result_too_wide", f"Select at most {MAX_COLUMNS} columns explicitly.")
    unsupported = {
        oracledb.DB_TYPE_LONG,
        oracledb.DB_TYPE_LONG_RAW,
        oracledb.DB_TYPE_JSON,
        oracledb.DB_TYPE_VECTOR,
        oracledb.DB_TYPE_OBJECT,
    }
    if any(column.type_code in unsupported for column in description):
        raise AppError(
            422,
            "unsupported_result",
            "Convert LONG, JSON, VECTOR and object values to bounded scalar expressions in SQL.",
        )
    columns = [column.name for column in description]
    rows = []
    has_more = False
    for _ in range(PREVIEW_LIMIT + 1):
        row = await cursor.fetchone()
        if row is None:
            break
        if len(rows) >= PREVIEW_LIMIT or budget[0] <= 0:
            has_more = True
            break
        cells = []
        for value, column in zip(row, description, strict=True):
            if isinstance(value, oracledb.AsyncLOB):
                if value.type in {oracledb.DB_TYPE_CLOB, oracledb.DB_TYPE_NCLOB}:
                    value = await value.read(1, CELL_LIMIT + 1)
                else:
                    value = {"kind": "unsupported"}
            elif isinstance(value, bytes):
                value = value[: CELL_LIMIT // 2 + 1].hex().upper()
            cell = serialize_cell(value, True, column.type_code.name)
            budget[0] -= len(str(cell)) if cell is not None else 4
            cells.append(cell)
        rows.append(cells)
    return {
        "columns": columns,
        "rows": rows,
        "has_more": has_more,
        "limit": PREVIEW_LIMIT,
        "cell_limit": CELL_LIMIT,
        "budget_exhausted": budget[0] <= 0,
    }


async def execute_script(connection, body):
    statements = split_script(body.sql)
    if any(s["kind"] != "query" for s in statements) and not body.confirmed:
        raise AppError(
            409,
            "confirmation_required",
            "Review and confirm the complete script before executing changes.",
        )
    # The session's connection is never shared with another user. Keep autocommit off.
    connection.autocommit = False
    results = []
    budget = [RESULT_CHARACTER_BUDGET]
    for index, statement in enumerate(statements, 1):
        started = time.monotonic()
        result = {"index": index, "kind": statement["kind"], "line": statement["line"]}
        try:
            with connection.cursor() as cursor:
                cursor.arraysize = 10
                cursor.prefetchrows = 0
                sql = statement["sql"]
                if statement["kind"] == "query":
                    # A fixed SQL limit avoids collisions with caller bind names.
                    sql = f"SELECT * FROM (\n{sql}\n) WHERE ROWNUM <= {PREVIEW_LIMIT + 1}"
                # prepare() is client-side; unlike parse(), it cannot execute DDL.
                cursor.prepare(sql, cache_statement=False)
                names = cursor.bindnames()
                supplied = {name.upper(): value for name, value in body.binds.items()}
                parameters = {
                    name: supplied[name.upper()] for name in names if name.upper() in supplied
                }
                await cursor.execute(None, parameters, fetch_decimals=True, fetch_lobs=True)
                if statement["kind"] == "query":
                    result["preview"] = await query_result(cursor, budget)
                else:
                    result["row_count"] = (
                        max(0, cursor.rowcount) if statement["kind"] == "dml" else None
                    )
                if cursor.warning:
                    result["warning"] = (
                        "Oracle completed with a warning; "
                        "a stored object may have compilation errors."
                    )
                result["success"] = True
        except oracledb.Error as exc:
            result.update(success=False, error=statement_error(exc))
        except AppError as exc:
            result.update(
                success=False, error={"code": exc.code, "message": exc.message, "offset": 0}
            )
        result["elapsed_ms"] = round((time.monotonic() - started) * 1000, 1)
        results.append(result)
        if not result["success"]:
            break
    return {
        "results": results,
        "completed": all(r["success"] for r in results),
        "statement_count": len(statements),
        "transaction_pending": connection.transaction_in_progress,
        "warning": DDL_WARNING,
    }
