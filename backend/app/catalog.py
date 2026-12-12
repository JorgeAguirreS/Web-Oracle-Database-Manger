"""Bounded, permission-aware object inspection using documented Oracle dictionary views."""

from datetime import date, datetime
from decimal import Decimal

import oracledb

from .errors import AppError
from .tables import COLUMN_KEYS, TableRepository

KINDS = {
    "views": "VIEW",
    "packages": "PACKAGE",
    "procedures": "PROCEDURE",
    "functions": "FUNCTION",
    "sequences": "SEQUENCE",
    "triggers": "TRIGGER",
    "indexes": "INDEX",
}
PAGE_SIZE = 100
SECTION_LIMIT = 200
SOURCE_LIMIT = 65536
PERMISSION_CODES = {"ORA-00942", "ORA-01031"}


def permission_error(exc):
    return bool(exc.args and getattr(exc.args[0], "full_code", "") in PERMISSION_CODES)


def scalar(value):
    if value is None:
        return None
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, str):
        return value if len(value) <= 4000 else value[:4000] + " … [truncated]"
    if isinstance(value, int | float | Decimal):
        return str(value)
    return "[unsupported metadata value]"


async def query(connection, sql, binds=None, limit=SECTION_LIMIT, offset=0):
    with connection.cursor() as cursor:
        cursor.arraysize = 25
        cursor.prefetchrows = 0
        await cursor.execute(
            sql + " OFFSET :catalog_offset ROWS FETCH NEXT :catalog_limit ROWS ONLY",
            {**(binds or {}), "catalog_offset": offset, "catalog_limit": limit + 1},
            fetch_decimals=True,
        )
        rows = await cursor.fetchmany(limit + 1)
    return rows[:limit], len(rows) > limit


async def section(connection, title, sql, columns, binds=None, *, optional=False):
    try:
        rows, more = await query(connection, sql, binds)
        return {
            "title": title,
            "columns": columns,
            "rows": [[scalar(v) for v in row] for row in rows],
            "has_more": more,
        }
    except oracledb.Error as exc:
        if not optional or not permission_error(exc):
            raise
        return {
            "title": title,
            "columns": columns,
            "rows": [],
            "has_more": False,
            "notice": "Your Oracle account cannot read this dictionary view. "
            "No elevated connection is used.",
            "restricted": True,
        }


def search_pattern(search):
    return "%" + search.upper().replace("~", "~~").replace("%", "~%").replace("_", "~_") + "%"


class CatalogRepository:
    async def listing(self, connection, schema, category, scope, search, offset):
        binds = {"pattern": search_pattern(search)}
        restricted = False
        if category in KINDS:
            sql = """SELECT owner, object_name, status FROM all_objects
                     WHERE object_type = :kind AND (:scope = 'accessible' OR owner = :owner)
                     AND UPPER(object_name) LIKE :pattern ESCAPE '~' ORDER BY owner, object_name"""
            binds.update(kind=KINDS[category], scope=scope, owner=schema)
            rows, more = await query(connection, sql, binds, PAGE_SIZE, offset)
            source = "ALL_OBJECTS"
            notice = (
                "Objects visible to your Oracle account."
                if scope == "accessible"
                else "Objects owned by your authenticated schema."
            )
        elif category == "users":
            sql = """SELECT username AS object_owner, username AS object_name, account_status
                     FROM dba_users WHERE UPPER(username) LIKE :pattern ESCAPE '~'
                     ORDER BY object_name"""
            try:
                rows, more = await query(connection, sql, binds, PAGE_SIZE, offset)
                source, notice = (
                    "DBA_USERS",
                    "Account metadata visible through your dictionary privileges.",
                )
            except oracledb.Error as exc:
                if not permission_error(exc):
                    raise
                rows, more = await query(
                    connection,
                    """SELECT username AS object_owner, username AS object_name,
                    CAST(NULL AS VARCHAR2(32)) FROM all_users
                    WHERE UPPER(username) LIKE :pattern ESCAPE '~' ORDER BY object_name""",
                    binds,
                    PAGE_SIZE,
                    offset,
                )
                source, restricted = "ALL_USERS", True
                notice = (
                    "Basic visible user identities only. Account status and other users' grants "
                    "require DBA dictionary privileges. Passwords and hashes are never queried."
                )
        else:
            try:
                rows, more = await query(
                    connection,
                    """SELECT CAST(NULL AS VARCHAR2(128)), tablespace_name, status
                    FROM dba_tablespaces WHERE UPPER(tablespace_name) LIKE :pattern ESCAPE '~'
                    ORDER BY tablespace_name""",
                    binds,
                    PAGE_SIZE,
                    offset,
                )
                source, notice = (
                    "DBA_TABLESPACES",
                    "Tablespace metadata visible through your dictionary privileges.",
                )
            except oracledb.Error as exc:
                if not permission_error(exc):
                    raise
                rows, more = await query(
                    connection,
                    """SELECT CAST(NULL AS VARCHAR2(128)), tablespace_name, status
                    FROM user_tablespaces WHERE UPPER(tablespace_name) LIKE :pattern ESCAPE '~'
                    ORDER BY tablespace_name""",
                    binds,
                    PAGE_SIZE,
                    offset,
                )
                source, restricted = "USER_TABLESPACES", True
                notice = (
                    "Tablespaces available to this account. Global capacity/usage may require "
                    "additional dictionary privileges."
                )
        return {
            "items": [{"owner": r[0], "name": r[1], "status": r[2]} for r in rows],
            "category": category,
            "source": source,
            "notice": notice,
            "restricted": restricted,
            "offset": offset,
            "limit": PAGE_SIZE,
            "has_more": more,
        }

    async def detail(self, connection, schema, category, owner, name, source_offset=0):
        if category == "users":
            return await self.user_detail(connection, schema, name)
        if category == "tablespaces":
            return await self.tablespace_detail(connection, name)
        owner = owner or schema
        binds = {"owner": owner, "name": name, "kind": KINDS[category]}
        rows, _ = await query(
            connection,
            """SELECT owner, object_name, object_type, status, created, last_ddl_time,
            temporary, generated FROM all_objects
            WHERE owner = :owner AND object_name = :name AND object_type = :kind""",
            binds,
        )
        if not rows:
            raise AppError(
                404,
                "object_not_found",
                "This object is no longer visible. Refresh the object list.",
            )
        properties = dict(
            zip(
                [
                    "Owner",
                    "Name",
                    "Type",
                    "Status",
                    "Created",
                    "Last DDL",
                    "Temporary",
                    "Generated",
                ],
                [scalar(v) for v in rows[0]],
                strict=True,
            )
        )
        binds = {"owner": rows[0][0], "name": rows[0][1]}
        result = {
            "name": name,
            "owner": owner,
            "category": category,
            "properties": properties,
            "sections": [],
            "notes": [
                "Metadata reflects your Oracle privileges; "
                "inspecting an object does not execute it."
            ],
        }
        sections = result["sections"]
        if category == "views":
            await self.view_detail(connection, binds, result)
        elif category in {"packages", "procedures", "functions"}:
            if category == "packages":
                sections.append(
                    await section(
                        connection,
                        "Package specification and body",
                        """SELECT object_type, status, created, last_ddl_time FROM all_objects
                    WHERE owner = :owner AND object_name = :name
                    AND object_type IN ('PACKAGE', 'PACKAGE BODY') ORDER BY object_type""",
                        ["Type", "Status", "Created", "Last DDL"],
                        binds,
                    )
                )
            sections.append(
                await section(
                    connection,
                    "Subprograms",
                    """SELECT procedure_name, subprogram_id, overload, object_type, authid,
                    deterministic, pipelined, parallel FROM all_procedures
                    WHERE owner = :owner AND object_name = :name ORDER BY subprogram_id""",
                    [
                        "Subprogram",
                        "ID",
                        "Overload",
                        "Type",
                        "Rights",
                        "Deterministic",
                        "Pipelined",
                        "Parallel",
                    ],
                    binds,
                )
            )
            predicate = (
                "package_name = :name"
                if category == "packages"
                else "package_name IS NULL AND object_name = :name"
            )
            sections.append(
                await section(
                    connection,
                    "Arguments and return values",
                    f"""SELECT object_name, overload, subprogram_id, argument_name, position,
                    sequence, in_out, data_type, type_owner, type_name, defaulted
                    FROM all_arguments WHERE owner = :owner AND {predicate}
                    ORDER BY subprogram_id, sequence""",
                    [
                        "Subprogram",
                        "Overload",
                        "ID",
                        "Argument (NULL at position 0 = return)",
                        "Position",
                        "Sequence",
                        "Direction",
                        "Type",
                        "Type owner",
                        "Type name",
                        "Defaulted",
                    ],
                    binds,
                )
            )
        elif category == "sequences":
            sections.append(
                await section(
                    connection,
                    "Sequence settings",
                    """SELECT min_value, max_value, increment_by, cycle_flag, order_flag,
                    cache_size, last_number
                FROM all_sequences WHERE sequence_owner = :owner AND sequence_name = :name""",
                    [
                        "Minimum",
                        "Maximum",
                        "Increment",
                        "Cycle",
                        "Ordered",
                        "Cache size",
                        "Last number",
                    ],
                    binds,
                )
            )
            result["notes"].append(
                "LAST_NUMBER is a persisted/cache allocation value, not the current value. "
                "NEXTVAL is never called by the explorer."
            )
        elif category == "triggers":
            sections.append(
                await section(
                    connection,
                    "Trigger definition",
                    """SELECT trigger_type, triggering_event, table_owner, table_name,
                    base_object_type, status, action_type, when_clause
                FROM all_triggers WHERE owner = :owner AND trigger_name = :name""",
                    [
                        "Timing/type",
                        "Event",
                        "Table owner",
                        "Table",
                        "Base type",
                        "Enabled status",
                        "Action type",
                        "WHEN condition",
                    ],
                    binds,
                )
            )
        elif category == "indexes":
            sections.append(
                await section(
                    connection,
                    "Index settings and statistics",
                    """SELECT index_type, table_owner, table_name, uniqueness, status,
                    tablespace_name, partitioned, visibility, blevel, distinct_keys,
                    num_rows, last_analyzed
                FROM all_indexes WHERE owner = :owner AND index_name = :name""",
                    [
                        "Type",
                        "Table owner",
                        "Table",
                        "Uniqueness",
                        "Status",
                        "Tablespace",
                        "Partitioned",
                        "Visibility",
                        "B-tree level",
                        "Distinct keys",
                        "Rows (statistics)",
                        "Last analyzed",
                    ],
                    binds,
                )
            )
            sections.append(
                await section(
                    connection,
                    "Index columns",
                    """SELECT column_position, column_name, descend, column_length
                FROM all_ind_columns WHERE index_owner = :owner AND index_name = :name
                ORDER BY column_position""",
                    ["Position", "Column", "Order", "Byte length"],
                    binds,
                )
            )
            sections.append(
                await section(
                    connection,
                    "Index expressions",
                    """SELECT column_position, column_expression
                FROM all_ind_expressions WHERE index_owner = :owner AND index_name = :name
                ORDER BY column_position""",
                    ["Position", "Expression"],
                    binds,
                )
            )
            result["notes"].append(
                "Statistics may be stale or NULL; no statistics are collected "
                "or indexes rebuilt by inspection."
            )
        if category in {"packages", "procedures", "functions", "triggers"}:
            result["source"] = await self.source(connection, binds, category, source_offset)
            sections.append(
                await section(
                    connection,
                    "Compilation diagnostics",
                    """SELECT type, sequence, line, position, attribute, message_number, text
                    FROM all_errors
                WHERE owner = :owner AND name = :name ORDER BY type, sequence""",
                    ["Type", "Sequence", "Line", "Position", "Severity", "Number", "Message"],
                    binds,
                )
            )
        sections.append(
            await section(
                connection,
                "Dependencies",
                """SELECT referenced_owner, referenced_name, referenced_type, dependency_type
                FROM all_dependencies
            WHERE owner = :owner AND name = :name AND type IN (:kind, :body_kind)
            ORDER BY referenced_owner, referenced_name, referenced_type""",
                ["Owner", "Referenced object", "Type", "Dependency"],
                {
                    **binds,
                    "kind": KINDS[category],
                    "body_kind": "PACKAGE BODY" if category == "packages" else KINDS[category],
                },
                optional=True,
            )
        )
        return result

    async def source(self, connection, binds, category, offset):
        rows, more = await query(
            connection,
            """SELECT type, line, text FROM all_source
            WHERE owner = :owner AND name = :name AND type IN (:kind, :body_kind)
            ORDER BY type, line""",
            {
                **binds,
                "kind": KINDS[category],
                "body_kind": "PACKAGE BODY" if category == "packages" else KINDS[category],
            },
            SECTION_LIMIT,
            offset,
        )
        used, chunks, truncated = 0, [], False
        for kind, line, text in rows:
            remaining = SOURCE_LIMIT - used
            if len(text or "") > remaining:
                truncated = True
                break
            text = text or ""
            used += len(text)
            chunks.append({"type": kind, "line": int(line), "text": text})
        return {
            "lines": chunks,
            "offset": offset,
            "limit": SECTION_LIMIT,
            "has_more": more or len(chunks) < len(rows),
            "truncated": truncated,
            "next_offset": offset + len(chunks),
        }

    async def view_detail(self, connection, binds, result):
        sections = result["sections"]
        columns, more = await query(
            connection,
            """SELECT column_name, data_type, nullable, column_id, data_length,
            char_length, char_used, data_precision, data_scale, data_type_owner
            FROM all_tab_columns WHERE owner = :owner AND table_name = :name ORDER BY column_id""",
            binds,
        )
        sections.append(
            {
                "title": "View columns",
                "columns": [
                    "Name",
                    "Type",
                    "Nullable",
                    "Position",
                    "Bytes",
                    "Characters",
                    "Semantics",
                    "Precision",
                    "Scale",
                    "Type owner",
                ],
                "rows": [[scalar(v) for v in row] for row in columns],
                "has_more": more,
            }
        )
        views, _ = await query(
            connection,
            """SELECT text_length, read_only, editioning_view, bequeath
            FROM all_views WHERE owner = :owner AND view_name = :name""",
            binds,
        )
        if views:
            result["properties"].update(
                dict(
                    zip(
                        ["Definition length", "Read only", "Editioning", "Bequeath"],
                        [scalar(v) for v in views[0]],
                        strict=True,
                    )
                )
            )
            if views[0][0] <= SOURCE_LIMIT:
                definitions, _ = await query(
                    connection,
                    "SELECT text FROM all_views WHERE owner = :owner AND view_name = :name",
                    binds,
                )
                result["definition"] = definitions[0][0] if definitions else ""
            else:
                result["notes"].append(
                    "View definition exceeds the 64 KiB inspection limit; it is not fetched."
                )

    async def view_preview(self, connection, schema, owner, name):
        owner = owner or schema
        binds = {"owner": owner, "name": name}
        views, _ = await query(
            connection,
            "SELECT owner, view_name FROM all_views WHERE owner = :owner AND view_name = :name",
            binds,
        )
        if not views:
            raise AppError(404, "object_not_found", "The view is not visible to your account.")
        columns, more = await query(
            connection,
            """SELECT column_name, data_type, nullable, column_id, data_length,
            char_length, char_used, data_precision, data_scale, data_type_owner
            FROM all_tab_columns WHERE owner = :owner AND table_name = :name ORDER BY column_id""",
            binds,
            200,
        )
        if more:
            raise AppError(
                422, "view_too_wide", "This view exceeds the 200-column metadata inspection limit."
            )
        metadata = [dict(zip(COLUMN_KEYS, row, strict=True)) for row in columns]
        for column in metadata:
            column["nullable"] = column["nullable"] == "Y"
        return await TableRepository().preview(connection, views[0][0], views[0][1], metadata)

    async def tablespace_detail(self, connection, name):
        fields = (
            "tablespace_name, block_size, status, contents, logging, extent_management, "
            "allocation_type, segment_space_management, bigfile, encrypted"
        )
        try:
            rows, _ = await query(
                connection,
                f"SELECT {fields} FROM dba_tablespaces WHERE tablespace_name = :name",
                {"name": name},
            )
            source = "DBA_TABLESPACES"
        except oracledb.Error as exc:
            if not permission_error(exc):
                raise
            rows, _ = await query(
                connection,
                f"SELECT {fields} FROM user_tablespaces WHERE tablespace_name = :name",
                {"name": name},
            )
            source = "USER_TABLESPACES"
        if not rows:
            raise AppError(
                404, "object_not_found", "This tablespace is not visible to your account."
            )
        properties = dict(
            zip(
                [
                    "Name",
                    "Block size",
                    "Status",
                    "Contents",
                    "Logging",
                    "Extent management",
                    "Allocation",
                    "Segment management",
                    "Bigfile",
                    "Encrypted",
                ],
                [scalar(v) for v in rows[0]],
                strict=True,
            )
        )
        sections = [
            await section(
                connection,
                "Your quota",
                "SELECT bytes, max_bytes, blocks, max_blocks FROM user_ts_quotas "
                "WHERE tablespace_name = :name",
                ["Used bytes", "Maximum bytes (-1 = unlimited)", "Blocks", "Maximum blocks"],
                {"name": name},
                optional=True,
            ),
            await section(
                connection,
                "Your allocated segments",
                "SELECT segment_type, COUNT(*), SUM(bytes) FROM user_segments "
                "WHERE tablespace_name = :name GROUP BY segment_type ORDER BY segment_type",
                ["Segment type", "Count", "Allocated bytes"],
                {"name": name},
                optional=True,
            ),
            await section(
                connection,
                "Database usage metrics",
                "SELECT used_space, tablespace_size, used_percent "
                "FROM dba_tablespace_usage_metrics WHERE tablespace_name = :name",
                ["Used blocks", "Capacity blocks", "Used percent"],
                {"name": name},
                optional=True,
            ),
        ]
        return {
            "name": name,
            "category": "tablespaces",
            "properties": properties,
            "sections": sections,
            "notes": [
                f"Source: {source}. Missing quota rows do not imply unlimited quota. "
                "Capacity metrics require separate privileges and can lag current activity."
            ],
        }

    async def user_detail(self, connection, schema, name):
        extended = (
            "username, user_id, account_status, created, default_tablespace, temporary_tablespace"
        )
        labels = [
            "Username",
            "User ID",
            "Account status",
            "Created",
            "Default tablespace",
            "Temporary tablespace",
        ]
        privileged = False
        try:
            rows, _ = await query(
                connection,
                f"SELECT {extended} FROM dba_users WHERE username = :name",
                {"name": name},
            )
            source, privileged = "DBA_USERS", True
        except oracledb.Error as exc:
            if not permission_error(exc):
                raise
            if name == schema:
                rows, _ = await query(
                    connection,
                    f"SELECT {extended} FROM user_users WHERE username = :name",
                    {"name": name},
                )
                source = "USER_USERS"
            else:
                rows, _ = await query(
                    connection,
                    "SELECT username, user_id, created, common, oracle_maintained "
                    "FROM all_users WHERE username = :name",
                    {"name": name},
                )
                labels, source = (
                    ["Username", "User ID", "Created", "Common", "Oracle maintained"],
                    "ALL_USERS",
                )
        if not rows:
            raise AppError(404, "object_not_found", "This user is not visible to your account.")
        sections = []
        if privileged:
            sections.append(
                await section(
                    connection,
                    "Granted roles",
                    "SELECT granted_role, admin_option, default_role FROM dba_role_privs "
                    "WHERE grantee = :name ORDER BY granted_role",
                    ["Role", "Admin option", "Default role"],
                    {"name": name},
                    optional=True,
                )
            )
            sections.append(
                await section(
                    connection,
                    "System privileges",
                    "SELECT privilege, admin_option FROM dba_sys_privs "
                    "WHERE grantee = :name ORDER BY privilege",
                    ["Privilege", "Admin option"],
                    {"name": name},
                    optional=True,
                )
            )
        elif name == schema:
            sections.append(
                await section(
                    connection,
                    "Your granted roles",
                    "SELECT granted_role, admin_option, default_role "
                    "FROM user_role_privs ORDER BY granted_role",
                    ["Role", "Admin option", "Default role"],
                    optional=True,
                )
            )
            sections.append(
                await section(
                    connection,
                    "Your system privileges",
                    "SELECT privilege, admin_option FROM user_sys_privs ORDER BY privilege",
                    ["Privilege", "Admin option"],
                    optional=True,
                )
            )
        return {
            "name": name,
            "category": "users",
            "properties": dict(zip(labels, [scalar(v) for v in rows[0]], strict=True)),
            "sections": sections,
            "notes": [
                f"Source: {source}. Other users' account details and grants require "
                "DBA dictionary access. Passwords and password hashes are never queried."
            ],
        }
