import asyncio
from contextlib import suppress

import oracledb

from .auth_diagnostics import auth_stage, authentication_trace
from .errors import AppError, oracle_error

IDENTITY_SQL = """
SELECT SYS_CONTEXT('USERENV', 'SESSION_USER'),
       SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'),
       SYS_CONTEXT('USERENV', 'SERVICE_NAME'),
       SYS_CONTEXT('USERENV', 'DB_NAME'),
       SYS_CONTEXT('USERENV', 'PROXY_USER')
FROM dual
"""


async def close_connection(connection):
    if connection is not None:
        with suppress(oracledb.Error, TimeoutError):
            async with asyncio.timeout(3):
                await connection.close()


class OracleGateway:
    def __init__(self, settings):
        self.settings = settings

    async def connect(self, username: str, password: str, destination=None):
        with authentication_trace(self.settings.auth_diagnostics):
            return await self._connect(username, password, destination)

    async def _connect(self, username: str, password: str, destination=None):
        destination = destination or self.settings.approved_destinations[0]
        connection = None
        stage = "oracle_connect"
        try:
            with auth_stage(stage):
                async with asyncio.timeout(self.settings.connect_timeout_seconds):
                    connection = await oracledb.connect_async(
                        user=username,
                        password=password,
                        host=destination.host,
                        port=destination.port,
                        service_name=destination.service,
                        tcp_connect_timeout=self.settings.connect_timeout_seconds,
                        retry_count=0,
                        stmtcachesize=10,
                    )
            connection.call_timeout = max(1, int(self.settings.query_timeout_seconds * 1000))
            # Connection establishment and post-login SQL have independent budgets.
            async with asyncio.timeout(self.settings.query_timeout_seconds):
                # Stable, explicit presentation of TIMESTAMP WITH LOCAL TIME ZONE.
                with connection.cursor() as cursor:
                    stage = "session_initialize"
                    with auth_stage(stage):
                        await cursor.execute("ALTER SESSION SET TIME_ZONE = '+00:00'")
                    stage = "identity_execute"
                    with auth_stage(stage):
                        await cursor.execute(IDENTITY_SQL)
                    stage = "identity_fetch"
                    with auth_stage(stage):
                        row = await cursor.fetchone()
                stage = "identity_verify"
                if not row or not all(row[:4]) or row[4] is not None or row[0] != row[1]:
                    raise AppError(
                        502, "identity_error", "Oracle session identity could not be verified."
                    )
                expected = (
                    username[1:-1]
                    if username.startswith('"') and username.endswith('"')
                    else username.upper()
                )
                if row[0] != expected:
                    raise AppError(
                        502, "identity_error", "Oracle session identity could not be verified."
                    )
                identity = dict(
                    zip(("username", "schema", "service", "database"), row[:4], strict=True)
                )
                return connection, identity
        except BaseException as exc:
            with auth_stage("failed_connection_cleanup"):
                await close_connection(connection)
            if isinstance(exc, TimeoutError):
                if stage != "oracle_connect":
                    raise AppError(
                        504,
                        "initialization_timeout",
                        "Oracle connected, but session initialization or identity verification "
                        "timed out.",
                    ) from None
                raise AppError(
                    504,
                    "connect_timeout",
                    "Oracle connection establishment timed out.",
                ) from None
            if isinstance(exc, oracledb.Error):
                raise oracle_error(exc, login=True) from None
            raise
