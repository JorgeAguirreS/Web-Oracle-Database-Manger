"""Event-loop selection shared by the server and authentication diagnostics."""

import asyncio
import sys


def create_event_loop():
    # Windows Python 3.11's Proactor transport can pass bytearray to the Oracle
    # Thin protocol, which requires bytes. Uvicorn's explicit loop factory must
    # select the compatible loop; changing a policy after startup is too late.
    if sys.platform == "win32" and sys.version_info < (3, 12):
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()


def require_compatible_event_loop():
    if (
        sys.platform == "win32"
        and sys.version_info < (3, 12)
        and isinstance(asyncio.get_running_loop(), asyncio.ProactorEventLoop)
    ):
        raise RuntimeError(
            "Oracle async connections require the compatibility event loop on Windows Python 3.11. "
            "Start with 'python -m app' or add '--loop app.runtime:create_event_loop' to Uvicorn."
        )
