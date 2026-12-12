import json
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, Field, model_validator

from .profiles import Destination, validate_destinations


class Settings(BaseModel):
    oracle_host: str = "127.0.0.1"
    oracle_port: int = Field(default=11521, ge=1, le=65535)
    oracle_service: str = "FREEPDB1"
    database_label: str = "Oracle Database Free"
    app_env: str = "development"
    allowed_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    cookie_secure: bool = False
    session_idle_seconds: int = Field(default=1800, ge=1)
    session_max_seconds: int = Field(default=28800, ge=1)
    max_sessions: int = Field(default=5, ge=1, le=100)
    max_login_concurrency: int = Field(default=2, ge=1, le=10)
    login_attempts: int = Field(default=8, ge=1)
    login_global_attempts: int = Field(default=40, ge=1)
    login_window_seconds: int = Field(default=300, ge=1)
    connect_timeout_seconds: float = Field(default=10, gt=0, le=60)
    query_timeout_seconds: float = Field(default=15, gt=0, le=120)
    session_sweep_seconds: float = Field(default=30, gt=0, le=60)
    auth_diagnostics: bool = False
    oracle_destinations: tuple[Destination, ...] = ()
    profile_store_path: str = str(
        Path(__file__).resolve().parents[1] / "data" / "connection-profiles.json"
    )

    @property
    def approved_destinations(self):
        return self.oracle_destinations or (
            Destination(
                id="default",
                label=self.database_label,
                host=self.oracle_host,
                port=self.oracle_port,
                service=self.oracle_service,
            ),
        )

    @property
    def request_timeouts(self):
        # A request may wait for a session lock and then execute a query.
        # Login can also wait for old-cookie cleanup and expired-session cleanup.
        # Each close is bounded to 3 seconds; allow 5 seconds for HTTP transport.
        return {
            "login_ms": math.ceil(
                (self.connect_timeout_seconds + 3 * self.query_timeout_seconds + 14) * 1000
            ),
            "request_ms": math.ceil((2 * self.query_timeout_seconds + 8) * 1000),
        }

    @property
    def cookie_name(self):
        return "__Host-oracle_session" if self.cookie_secure else "oracle_session"

    @model_validator(mode="after")
    def validate_environment(self):
        validate_destinations(self.approved_destinations)
        if self.app_env not in {"development", "production"}:
            raise ValueError("APP_ENV must be development or production.")
        if not self.allowed_origins:
            raise ValueError("At least one explicit origin is required.")
        for origin in self.allowed_origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or "*" in origin
            ):
                raise ValueError("ALLOWED_ORIGINS must contain exact HTTP(S) origins.")
        if self.app_env == "production" and (
            not self.cookie_secure
            or any(not origin.startswith("https://") for origin in self.allowed_origins)
        ):
            raise ValueError("Production requires secure cookies and HTTPS origins.")
        return self

    @classmethod
    def from_env(cls, env_file=None):
        env_file = env_file or Path(__file__).resolve().parents[1] / ".env"
        # Do not promote .env values to process overrides: later reads must see file edits.
        file_values = dotenv_values(env_file)
        values = {
            name: os.environ.get(name.upper(), file_values.get(name.upper()))
            for name in cls.model_fields
            if name.upper() in os.environ or file_values.get(name.upper()) is not None
        }
        if "allowed_origins" in values:
            values["allowed_origins"] = tuple(
                item.strip() for item in values["allowed_origins"].split(",") if item.strip()
            )
        if "oracle_destinations" in values:
            values["oracle_destinations"] = validate_destinations(
                json.loads(values["oracle_destinations"])
            )
        return cls(**values)
