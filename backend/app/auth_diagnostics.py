"""Opt-in authentication timings. Never include connection arguments or returned data."""

import asyncio
import logging
import platform
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

import oracledb

logger = logging.getLogger("uvicorn.error.auth")
_attempt = ContextVar("auth_attempt", default=None)


@contextmanager
def authentication_trace(enabled):
    if not enabled or _attempt.get() is not None:
        yield
        return
    token = _attempt.set(uuid.uuid4().hex[:12])
    try:
        with auth_stage("authentication"):
            yield
    finally:
        _attempt.reset(token)


@contextmanager
def auth_stage(name):
    attempt = _attempt.get()
    if attempt is None:
        yield
        return
    start = time.monotonic()
    logger.info("auth attempt=%s stage=%s event=start", attempt, name)
    outcome = "ok"
    try:
        yield
    except TimeoutError:
        outcome = "timeout"
        raise
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except BaseException:
        outcome = "error"
        raise
    finally:
        logger.info(
            "auth attempt=%s stage=%s event=end outcome=%s elapsed_ms=%.1f",
            attempt,
            name,
            outcome,
            (time.monotonic() - start) * 1000,
        )


def log_runtime(settings):
    """Only fixed, non-secret runtime information. No usernames, DSNs, or tokens."""
    logger.info(
        "auth_runtime python=%s platform=%s driver=%s loop=%s "
        "connect_timeout_s=%s query_timeout_s=%s",
        platform.python_version(),
        platform.system(),
        oracledb.__version__,
        type(asyncio.get_running_loop()).__name__,
        settings.connect_timeout_seconds,
        settings.query_timeout_seconds,
    )
