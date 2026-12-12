"""Run with python -m app.diagnose_auth. Passwords travel only through private stdin pipes."""

import asyncio
import getpass
import json
import logging
import subprocess
import sys

import oracledb

from .auth_diagnostics import auth_stage, authentication_trace, log_runtime
from .config import Settings
from .errors import AppError, oracle_error
from .oracle import IDENTITY_SQL, OracleGateway, close_connection
from .runtime import create_event_loop
from .sessions import SessionStore


def sync_probe(settings, username, password):
    destination = settings.approved_destinations[0]
    connection = None
    try:
        with auth_stage("oracle_connect_sync"):
            connection = oracledb.connect(
                user=username,
                password=password,
                host=destination.host,
                port=destination.port,
                service_name=destination.service,
                tcp_connect_timeout=settings.connect_timeout_seconds,
                retry_count=0,
                stmtcachesize=10,
            )
        connection.call_timeout = int(settings.query_timeout_seconds * 1000)
        with connection.cursor() as cursor:
            with auth_stage("session_initialize"):
                cursor.execute("ALTER SESSION SET TIME_ZONE = '+00:00'")
            with auth_stage("identity_execute"):
                cursor.execute(IDENTITY_SQL)
            with auth_stage("identity_fetch"):
                row = cursor.fetchone()
            if not row or not all(row[:4]):
                raise AppError(502, "identity_error", "Identity verification failed.")
    finally:
        if connection is not None:
            with auth_stage("connection_close"):
                connection.close()


async def async_probe(settings, username, password, mode):
    log_runtime(settings)
    destination = settings.approved_destinations[0]
    if mode == "application":
        store = SessionStore(settings, OracleGateway(settings))
        try:
            await store.login(username, password)
        finally:
            await store.close_all()
        return
    connection = None
    try:
        with auth_stage("oracle_connect_async"):
            async with asyncio.timeout(settings.connect_timeout_seconds):
                connection = await oracledb.connect_async(
                    user=username,
                    password=password,
                    host=destination.host,
                    port=destination.port,
                    service_name=destination.service,
                    tcp_connect_timeout=settings.connect_timeout_seconds,
                    retry_count=0,
                    stmtcachesize=10,
                )
        connection.call_timeout = int(settings.query_timeout_seconds * 1000)
        async with asyncio.timeout(settings.query_timeout_seconds):
            with connection.cursor() as cursor:
                with auth_stage("session_initialize"):
                    await cursor.execute("ALTER SESSION SET TIME_ZONE = '+00:00'")
                with auth_stage("identity_execute"):
                    await cursor.execute(IDENTITY_SQL)
                with auth_stage("identity_fetch"):
                    await cursor.fetchone()
    finally:
        with auth_stage("connection_close"):
            await close_connection(connection)


def child(mode):
    credentials = json.loads(sys.stdin.read())
    settings = Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        with authentication_trace(True):
            if mode == "sync":
                sync_probe(settings, **credentials)
            else:
                with asyncio.Runner(loop_factory=create_event_loop) as runner:
                    runner.run(async_probe(settings, **credentials, mode=mode))
    except oracledb.Error as exc:
        error = oracle_error(exc, login=True)
        print(f"probe={mode} outcome=error code={error.code}", flush=True)
        return 2
    except AppError as exc:
        print(f"probe={mode} outcome=error code={exc.code}", flush=True)
        return 2
    except BaseException as exc:
        print(f"probe={mode} outcome=error type={type(exc).__name__}", flush=True)
        return 2
    print(f"probe={mode} outcome=ok", flush=True)
    return 0


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        return child(sys.argv[2])
    settings = Settings.from_env()
    print("Read-only authentication comparison; no rows or credentials will be printed.")
    print("Each probe starts a fresh Python process. No VPS or container changes are made.")
    username = getpass.getpass("Oracle username (hidden): ")
    password = getpass.getpass("Oracle password: ")
    credentials = json.dumps({"username": username, "password": password})
    budget = settings.connect_timeout_seconds + 3 * settings.query_timeout_seconds + 15
    for mode in ("sync", "async", "application"):
        print(f"\nprobe={mode} watchdog_seconds={budget}", flush=True)
        try:
            result = subprocess.run(
                [sys.executable, "-m", "app.diagnose_auth", "--child", mode],
                input=credentials,
                text=True,
                timeout=budget,
                check=False,
            )
        except subprocess.TimeoutExpired:
            print(f"probe={mode} outcome=process_timeout (possible blocked event loop)")
            return 2
        if result.returncode:
            # Avoid repeating failed credentials and potentially locking an Oracle account.
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
