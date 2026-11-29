from __future__ import annotations

import ssl

import httpx

from edgecheck.probes.http import HttpxProbe, make_http_client


def _probe(handler: httpx.MockTransport) -> HttpxProbe:
    return HttpxProbe(httpx.AsyncClient(transport=handler))


async def test_basic_fetch_lowercases_headers_and_limits_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers=[("Server", "nginx"), ("X-Multi", "a"), ("x-multi", "b")],
            content=b"x" * 10000,
        )

    info = await _probe(httpx.MockTransport(handler)).fetch("https://app.example.com/")
    assert info.status == 200
    assert info.headers["server"] == "nginx"
    assert info.headers["x-multi"] == "a, b"
    assert len(info.body_snippet) == 4096
    assert info.error is None


async def test_connect_ip_sets_host_header_and_sni() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    probe = _probe(httpx.MockTransport(handler))
    await probe.fetch("https://app.example.com/path?q=1", connect_ip="203.0.113.7")
    await probe.fetch("https://app.example.com:8443/", connect_ip="2001:db8::1")
    first, second = seen
    assert first.url.host == "203.0.113.7"
    assert first.url.path == "/path"
    assert first.headers["host"] == "app.example.com"
    assert first.extensions["sni_hostname"] == "app.example.com"
    assert second.url.host == "2001:db8::1"
    assert second.headers["host"] == "app.example.com:8443"
    assert second.extensions["sni_hostname"] == "app.example.com"


async def test_no_connect_ip_leaves_url_alone() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    await _probe(httpx.MockTransport(handler)).fetch("http://app.example.com/")
    assert seen[0].url.host == "app.example.com"
    assert "sni_hostname" not in seen[0].extensions


async def test_redirect_not_followed_by_default_and_location_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"Location": "https://app.example.com/"})

    info = await _probe(httpx.MockTransport(handler)).fetch("http://app.example.com/")
    assert info.status == 301
    assert info.location == "https://app.example.com/"


async def test_follows_same_host_redirects_up_to_three() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(302, headers={"Location": f"/n{len(hits)}"})

    info = await _probe(httpx.MockTransport(handler)).fetch(
        "http://app.example.com/", follow_redirects=True
    )
    assert len(hits) == 4  # initial + 3 redirects
    assert info.status == 302


async def test_follow_redirect_to_https_same_host_with_connect_ip() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.scheme == "http":
            return httpx.Response(301, headers={"Location": "https://app.example.com/home"})
        return httpx.Response(200, text="ok")

    info = await _probe(httpx.MockTransport(handler)).fetch(
        "http://app.example.com/", connect_ip="203.0.113.7", follow_redirects=True
    )
    assert info.status == 200
    assert info.url == "https://app.example.com/home"
    assert seen[1].extensions["sni_hostname"] == "app.example.com"
    assert seen[1].url.host == "203.0.113.7"


async def test_does_not_follow_off_host_redirect() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://evil.example.net/"})

    info = await _probe(httpx.MockTransport(handler)).fetch(
        "https://app.example.com/", follow_redirects=True
    )
    assert hits == ["app.example.com"]
    assert info.status == 302
    assert info.location == "https://evil.example.net/"


async def test_error_mapping() -> None:
    def make(exc: Exception) -> HttpxProbe:
        def handler(request: httpx.Request) -> httpx.Response:
            raise exc

        return _probe(httpx.MockTransport(handler))

    url = "https://app.example.com/"
    assert (await make(httpx.ConnectTimeout("t")).fetch(url)).error == "timeout"
    assert (await make(httpx.ConnectError("refused")).fetch(url)).error == "refused"
    tls_exc = httpx.ConnectError("verify failed")
    tls_exc.__cause__ = ssl.SSLCertVerificationError("bad cert")
    tls_info = await make(tls_exc).fetch(url)
    assert tls_info.error == "tls"
    assert tls_info.status is None
    assert (await make(httpx.ReadError("boom")).fetch(url)).error == "ReadError"
    tls_read = httpx.ReadError("x")
    tls_read.__cause__ = ssl.SSLError("y")
    assert (await make(tls_read).fetch(url)).error == "tls"


async def test_make_http_client_defaults() -> None:
    async with make_http_client(3.0) as client:
        assert client.headers["user-agent"].startswith("edgecheck/")
        assert client.follow_redirects is False
        assert client.timeout.read == 3.0
