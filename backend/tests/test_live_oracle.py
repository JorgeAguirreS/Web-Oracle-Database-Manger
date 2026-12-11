"""Opt-in, read-only checks. No objects are created, changed, or dropped."""

import asyncio
import os

import pytest

from app.config import Settings
from app.oracle import OracleGateway, close_connection
from app.runtime import create_event_loop
from app.tables import TableRepository


@pytest.mark.live
def test_live_identity_metadata_and_preview():
    if os.getenv("ORACLE_LIVE_TESTS") != "1":
        pytest.skip("Live Oracle checks require explicit opt-in and authorized credentials.")
    username = os.getenv("ORACLE_TEST_USERNAME")
    password = os.getenv("ORACLE_TEST_PASSWORD")
    if not username or not password:
        pytest.fail(
            "Set temporary ORACLE_TEST_USERNAME and ORACLE_TEST_PASSWORD environment variables."
        )
    with asyncio.Runner(loop_factory=create_event_loop) as runner:
        runner.run(verify_identity_metadata_and_preview(username, password))


async def verify_identity_metadata_and_preview(username, password):
    connection, identity = await OracleGateway(Settings.from_env()).connect(username, password)
    try:
        assert identity["username"] and identity["service"]
        repository = TableRepository()
        listing = await repository.list_tables(connection)
        table = os.getenv("ORACLE_TEST_TABLE")
        if not table:
            pytest.fail(
                "Set ORACLE_TEST_TABLE to an existing dedicated test table to verify the preview."
            )
        assert table in listing["tables"]
        result = await repository.inspect(connection, identity["schema"], table)
        assert result["columns"]
        assert len(result["preview"]["rows"]) <= 200
    finally:
        await close_connection(connection)
