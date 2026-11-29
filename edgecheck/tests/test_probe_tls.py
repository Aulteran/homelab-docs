from __future__ import annotations

import asyncio
import ssl
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta

import pytest
import trustme

from edgecheck.probes.tls import SslTlsProbe

HOST = "good.example.test"


async def _serve(cert: trustme.LeafCert) -> tuple[asyncio.Server, int]:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    cert.configure_cert(ctx)

    async def handle(_r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        w.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=ctx)
    return server, server.sockets[0].getsockname()[1]


@pytest.fixture
def ca() -> trustme.CA:
    return trustme.CA()


@pytest.fixture
def trusting(ca: trustme.CA) -> Callable[[], ssl.SSLContext]:
    def factory() -> ssl.SSLContext:
        ctx = ssl.create_default_context()
        ca.configure_trust(ctx)
        return ctx

    return factory


@pytest.fixture
async def good_server(ca: trustme.CA) -> AsyncIterator[int]:
    server, port = await _serve(ca.issue_cert(HOST, "127.0.0.1"))
    yield port
    server.close()
    await server.wait_closed()


async def test_valid_cert_parsed(good_server: int, trusting: Callable[[], ssl.SSLContext]) -> None:
    probe = SslTlsProbe(timeout=3.0, context_factory=trusting)
    info = await probe.inspect(HOST, good_server, address="127.0.0.1")
    assert info.ok is True
    assert info.error_kind is None
    assert info.protocol is not None and info.protocol.startswith("TLSv1")
    assert info.not_after is not None and info.not_after > datetime.now(UTC)
    assert HOST in info.sans


async def test_hostname_mismatch(good_server: int, trusting: Callable[[], ssl.SSLContext]) -> None:
    probe = SslTlsProbe(timeout=3.0, context_factory=trusting)
    info = await probe.inspect("other.example.test", good_server, address="127.0.0.1")
    assert info.ok is False
    assert info.error_kind == "hostname_mismatch"
    assert info.error_code == 62


async def test_expired(ca: trustme.CA, trusting: Callable[[], ssl.SSLContext]) -> None:
    now = datetime.now(UTC)
    cert = ca.issue_cert(
        HOST, not_before=now - timedelta(days=30), not_after=now - timedelta(days=1)
    )
    server, port = await _serve(cert)
    try:
        info = await SslTlsProbe(timeout=3.0, context_factory=trusting).inspect(
            HOST, port, address="127.0.0.1"
        )
    finally:
        server.close()
        await server.wait_closed()
    assert info.error_kind == "expired"
    assert info.error_code == 10
    assert info.not_after is None


async def test_untrusted_with_default_context(good_server: int) -> None:
    info = await SslTlsProbe(timeout=3.0).inspect(HOST, good_server, address="127.0.0.1")
    assert info.ok is False
    assert info.error_kind == "untrusted"
    assert info.error_code in {18, 19, 20, 21}


async def test_refused_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    server = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    info = await SslTlsProbe(timeout=1.0).inspect("127.0.0.1", port)
    assert info.error_kind == "refused"

    async def hang(*_a: object, **_k: object) -> None:
        await asyncio.sleep(10)

    monkeypatch.setattr(asyncio, "open_connection", hang)
    assert (await SslTlsProbe(timeout=0.05).inspect("127.0.0.1", 1)).error_kind == "timeout"
    assert await SslTlsProbe(timeout=0.05).accepts_legacy("127.0.0.1", 1) is None


async def test_handshake_error_on_non_tls_server(trusting: Callable[[], ssl.SSLContext]) -> None:
    async def plain(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        w.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        await w.drain()
        w.close()

    server = await asyncio.start_server(plain, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        probe = SslTlsProbe(timeout=3.0, context_factory=trusting)
        info = await probe.inspect("127.0.0.1", port)
        assert info.error_kind == "handshake"
        # Server does not speak TLS at all: never reported as accepting legacy protocols.
        assert await probe.accepts_legacy("127.0.0.1", port) in (False, None)
    finally:
        server.close()
        await server.wait_closed()


async def test_accepts_legacy_modern_only_server(good_server: int) -> None:
    # Server negotiates TLS 1.2+, so a 1.0/1.1-only client is rejected (False) or the local
    # OpenSSL cannot attempt it (None). It must never be True.
    result = await SslTlsProbe(timeout=3.0).accepts_legacy(HOST, good_server, address="127.0.0.1")
    assert result in (False, None)


async def test_accepts_legacy_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = SslTlsProbe(timeout=1.0)

    class _Writer:
        def close(self) -> None: ...

        async def wait_closed(self) -> None: ...

    async def ok(*_a: object, **_k: object) -> tuple[None, _Writer]:
        return None, _Writer()

    monkeypatch.setattr(asyncio, "open_connection", ok)
    assert await probe.accepts_legacy("h", 443) is True

    def failing(reason: str) -> Callable[..., object]:
        async def raiser(*_a: object, **_k: object) -> None:
            err = ssl.SSLError(1, f"[SSL] {reason}")
            err.reason = reason
            raise err

        return raiser

    monkeypatch.setattr(asyncio, "open_connection", failing("TLSV1_ALERT_PROTOCOL_VERSION"))
    assert await probe.accepts_legacy("h", 443) is False
    monkeypatch.setattr(asyncio, "open_connection", failing("NO_PROTOCOLS_AVAILABLE"))
    assert await probe.accepts_legacy("h", 443) is None


async def test_accepts_legacy_local_context_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self: ssl.SSLContext, _ciphers: str) -> None:
        raise ssl.SSLError("no ciphers")

    monkeypatch.setattr(ssl.SSLContext, "set_ciphers", boom)
    assert await SslTlsProbe(timeout=1.0).accepts_legacy("h", 443) is None
