from collections import deque
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ORIGIN = {"Origin": "http://localhost:5173"}
IDENTITY = {"username": "STUDENT", "schema": "STUDENT", "service": "FREEPDB1", "database": "FREE"}


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows = []
        self.closed = False
        self.arraysize = 100
        self.prefetchrows = 2

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    async def execute(self, sql, parameters=None, **options):
        self.connection.executions.append((sql, parameters, options, self))
        result = self.connection.steps.popleft()
        if isinstance(result, BaseException):
            raise result
        self.rows = result

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return self.rows

    async def fetchmany(self, limit):
        self.connection.fetch_limits.append(limit)
        return self.rows[:limit]


class FakeConnection:
    def __init__(self, steps=()):
        self.steps = deque(steps)
        self.executions = []
        self.fetch_limits = []
        self.close = AsyncMock()
        self.ping = AsyncMock()
        self.transaction_in_progress = False

    def cursor(self):
        return FakeCursor(self)


@pytest.fixture
def gateway():
    instance = AsyncMock()
    instance.connections = []

    async def connect(username, password, destination=None):
        connection = FakeConnection()
        instance.connections.append(connection)
        return connection, {**IDENTITY, "username": username.upper(), "schema": username.upper()}

    instance.connect.side_effect = connect
    return instance


@pytest.fixture
def app(gateway, tmp_path):
    return create_app(Settings(profile_store_path=str(tmp_path / "profiles.json")), gateway)


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as instance:
        yield instance


def login(client, username="student"):
    response = client.post(
        "/api/auth/login", json={"username": username, "password": "test-password"}, headers=ORIGIN
    )
    if response.status_code == 200:
        client.headers["X-Session-Token"] = response.json()["csrf_token"]
    return response
