from __future__ import annotations

import asyncio

from edgecheck.probes.ports import TcpPortProbe


async def test_open_port_detected() -> None:
    server = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        assert await TcpPortProbe(timeout=2.0).is_open("127.0.0.1", port) is True
    finally:
        server.close()
        await server.wait_closed()


async def test_closed_port_detected() -> None:
    server = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    assert await TcpPortProbe(timeout=1.0).is_open("127.0.0.1", port) is False


async def test_timeout_is_closed(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async def hang(*_a: object, **_k: object) -> None:
        await asyncio.sleep(10)

    monkeypatch.setattr(asyncio, "open_connection", hang)
    assert await TcpPortProbe(timeout=0.05).is_open("127.0.0.1", 1) is False
