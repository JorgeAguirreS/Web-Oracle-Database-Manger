import asyncio
import sys
from unittest.mock import Mock

import pytest

from app import runtime


def test_windows_python_311_selects_compatible_loop(monkeypatch):
    selector = Mock()
    default = Mock()
    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setattr(runtime.sys, "version_info", (3, 11, 3))
    monkeypatch.setattr(runtime.asyncio, "SelectorEventLoop", selector)
    monkeypatch.setattr(runtime.asyncio, "new_event_loop", default)
    assert runtime.create_event_loop() is selector.return_value
    default.assert_not_called()


def test_other_runtimes_keep_the_default_loop(monkeypatch):
    default = Mock()
    monkeypatch.setattr(runtime.asyncio, "new_event_loop", default)
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    assert runtime.create_event_loop() is default.return_value
    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setattr(runtime.sys, "version_info", (3, 12, 0))
    assert runtime.create_event_loop() is default.return_value


def test_legacy_startup_fails_fast_instead_of_hanging_on_login(monkeypatch):
    class Proactor:
        pass

    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setattr(runtime.sys, "version_info", (3, 11, 3))
    monkeypatch.setattr(runtime.asyncio, "ProactorEventLoop", Proactor, raising=False)
    monkeypatch.setattr(runtime.asyncio, "get_running_loop", lambda: Proactor())
    with pytest.raises(RuntimeError, match="python -m app"):
        runtime.require_compatible_event_loop()


def test_local_startup_passes_explicit_factory_to_uvicorn(monkeypatch):
    from app import __main__

    run = Mock()
    monkeypatch.setattr(__main__.uvicorn, "run", run)
    __main__.main()
    assert run.call_args.kwargs["loop"] == "app.runtime:create_event_loop"
    assert run.call_args.kwargs["workers"] == 1
    assert run.call_args.kwargs["host"] == "127.0.0.1"
    assert run.call_args.kwargs["proxy_headers"] is False


def test_selected_transport_delivers_bytes_to_protocol():
    """Exercise the actual socket callback that failed in Oracle, without Oracle credentials."""

    async def probe():
        loop = asyncio.get_running_loop()
        result = loop.create_future()

        class Receiver(asyncio.Protocol):
            def data_received(self, data):
                if not result.done():
                    result.set_result(type(data))

        class Sender(asyncio.Protocol):
            def connection_made(self, transport):
                transport.write(b"test-packet" * 5)
                transport.close()

        server = await loop.create_server(Sender, "127.0.0.1", 0)
        transport = None
        try:
            port = server.sockets[0].getsockname()[1]
            transport, _ = await loop.create_connection(Receiver, "127.0.0.1", port)
            assert await asyncio.wait_for(result, 3) is bytes
        finally:
            if transport:
                transport.close()
            server.close()
            await server.wait_closed()

    with asyncio.Runner(loop_factory=runtime.create_event_loop) as runner:
        if sys.platform == "win32" and sys.version_info < (3, 12):
            assert isinstance(runner.get_loop(), asyncio.SelectorEventLoop)
        runner.run(probe())
