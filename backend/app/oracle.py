import asyncio
from contextlib import suppress

import oracledb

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

    async def connect(self, username: str, password: str):
        connection = None
        try:
            async with asyncio.timeout(self.settings.connect_timeout_seconds):
                connection = await oracledb.connect_async(
                    user=username,
                    password=password,
                    host=self.settings.oracle_host,
                    port=self.settings.oracle_port,
                    service_name=self.settings.oracle_service,
                    tcp_connect_timeout=self.settings.connect_timeout_seconds,
                    retry_count=0,
                    stmtcachesize=10,
                )
                connection.call_timeout = int(self.settings.query_timeout_seconds * 1000)
                # Stable, explicit presentation of TIMESTAMP WITH LOCAL TIME ZONE.
                with connection.cursor() as cursor:
                    await cursor.execute("ALTER SESSION SET TIME_ZONE = '+00:00'")
                    await cursor.execute(IDENTITY_SQL)
                    row = await cursor.fetchone()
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
            await close_connection(connection)
            if isinstance(exc, TimeoutError):
                raise AppError(
                    504,
                    "connect_timeout",
                    "Oracle connection timed out. Check the service or SSH tunnel.",
                ) from None
            if isinstance(exc, oracledb.Error):
                raise oracle_error(exc, login=True) from None
            raise
