from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from edgecheck.collectors.base import CollectorError, make_api_client
from edgecheck.collectors.npm import NpmCollector, parse_expires
from edgecheck.redact import clear_secrets
from tests.conftest import make_config

FIX = Path(__file__).parent / "fixtures"
URL = "https://npm.example.com:81"
IDENTITY = "admin@example.com"
SECRET = "npm-test-secret-XXXX"
JWT = "npm-test-jwt-XXXX"


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text())


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_secrets()
    monkeypatch.setenv("NPM_URL", URL + "/")
    monkeypatch.setenv("NPM_IDENTITY", IDENTITY)
    monkeypatch.setenv("NPM_SECRET", SECRET)
    yield
    clear_secrets()


def cfg(**npm: Any) -> Any:
    return make_config(sources={"npm": {"enabled": True, **npm}})


async def test_collect_normalizes_int_bools() -> None:
    c = cfg()
    with respx.mock(assert_all_called=True) as router:
        tok = router.post(f"{URL}/api/tokens").respond(json=load("npm_token.json"))
        hosts = router.get(f"{URL}/api/nginx/proxy-hosts", params={"expand": "certificate"})
        hosts.respond(json=load("npm_proxy_hosts.json"))
        async with make_api_client(c) as client:
            out = await NpmCollector(c, client).collect()
        assert json.loads(tok.calls[0].request.content) == {"identity": IDENTITY, "secret": SECRET}
        assert hosts.calls[0].request.headers["authorization"] == f"Bearer {JWT}"
    assert [p.id for p in out.proxy_hosts] == [1, 2, 3]
    p1, p2, p3 = out.proxy_hosts
    assert p1.enabled is False and p1.certificate_id == 0 and p1.cert_expires is None
    assert p1.access_list_id == 3 and p1.forward_port == 8006
    assert p2.enabled is True and p2.ssl_forced is True and p2.block_exploits is True
    assert p2.hsts_enabled is False and p2.http2_support is True
    assert p2.domain_names == ["media.example.com", "files.example.com"]
    assert p2.certificate_id == 5 and p2.cert_name == "media cert"
    assert p2.cert_expires == datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
    assert p3.enabled is True and p3.cert_expires is None
    assert out.warnings == []


def test_parse_expires_formats() -> None:
    assert parse_expires("2027-03-01 12:00:00") == datetime(2027, 3, 1, 12, tzinfo=UTC)
    assert parse_expires("2027-03-01T12:00:00Z") == datetime(2027, 3, 1, 12, tzinfo=UTC)
    assert parse_expires("2027-03-01T14:00:00+02:00") == datetime(2027, 3, 1, 12, tzinfo=UTC)
    assert parse_expires("2027-03-01") == datetime(2027, 3, 1, tzinfo=UTC)
    assert parse_expires("2027-03-01T12:00:00.123+0000") == datetime(
        2027, 3, 1, 12, 0, 0, 123000, tzinfo=UTC
    )
    assert parse_expires("garbage") is None
    assert parse_expires(None) is None
    assert parse_expires("") is None


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_login_failure_hides_credentials(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    c = cfg()
    caplog.set_level(logging.DEBUG)
    with respx.mock() as router:
        router.post(f"{URL}/api/tokens").respond(status, json={"error": {"message": "nope"}})
        async with make_api_client(c) as client:
            with pytest.raises(CollectorError) as ei:
                await NpmCollector(c, client).collect()
    for s in (SECRET, IDENTITY):
        assert s not in str(ei.value) and s not in caplog.text


async def test_login_server_error_and_bad_token() -> None:
    c = cfg()
    async with make_api_client(c) as client:
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").respond(500)
            with pytest.raises(CollectorError, match="HTTP 500"):
                await NpmCollector(c, client).collect()
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").respond(200, json={"nope": 1})
            with pytest.raises(CollectorError, match="did not return a token"):
                await NpmCollector(c, client).collect()
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").respond(200, text="not json")
            with pytest.raises(CollectorError, match="did not return a token"):
                await NpmCollector(c, client).collect()


async def test_listing_failures() -> None:
    c = cfg()
    async with make_api_client(c) as client:
        for status, body, match in [
            (401, None, "rejected the token"),
            (500, None, "HTTP 500"),
            (200, {"not": "list"}, "unexpected"),
        ]:
            with respx.mock() as router:
                router.post(f"{URL}/api/tokens").respond(json=load("npm_token.json"))
                router.get(f"{URL}/api/nginx/proxy-hosts").respond(status, json=body)
                with pytest.raises(CollectorError, match=match) as ei:
                    await NpmCollector(c, client).collect()
                assert JWT not in str(ei.value)
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").respond(json=load("npm_token.json"))
            router.get(f"{URL}/api/nginx/proxy-hosts").respond(200, text="x")
            with pytest.raises(CollectorError, match="unexpected"):
                await NpmCollector(c, client).collect()


async def test_unparseable_host_skipped_with_warning() -> None:
    c = cfg()
    async with make_api_client(c) as client:
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").respond(json=load("npm_token.json"))
            router.get(f"{URL}/api/nginx/proxy-hosts").respond(json=[{"id": "x"}, "junk"])
            out = await NpmCollector(c, client).collect()
    assert out.proxy_hosts == [] and len(out.warnings) == 2


async def test_network_errors_redacted() -> None:
    c = cfg()
    async with make_api_client(c) as client:
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").mock(side_effect=httpx.ConnectError(SECRET))
            with pytest.raises(CollectorError) as ei:
                await NpmCollector(c, client).collect()
        assert SECRET not in str(ei.value)
        with respx.mock() as router:
            router.post(f"{URL}/api/tokens").respond(json=load("npm_token.json"))
            router.get(f"{URL}/api/nginx/proxy-hosts").mock(side_effect=httpx.ReadTimeout(JWT))
            with pytest.raises(CollectorError) as ei:
                await NpmCollector(c, client).collect()
        assert JWT not in str(ei.value) and "ReadTimeout" in str(ei.value)


async def test_missing_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NPM_SECRET")
    c = cfg()
    async with make_api_client(c) as client:
        with pytest.raises(CollectorError, match="NPM_SECRET"):
            await NpmCollector(c, client).collect()


@pytest.mark.parametrize(
    ("url", "warns"),
    [
        ("http://npm.example.com:81", True),
        ("http://203.0.113.5:81", True),
        ("http://localhost:81", False),
        ("http://192.168.1.5:81", False),
        ("http://100.100.1.1:81", False),
        ("http://127.0.0.1:81", False),
        ("https://npm.example.com", False),
    ],
)
async def test_plain_http_warning(monkeypatch: pytest.MonkeyPatch, url: str, warns: bool) -> None:
    monkeypatch.setenv("NPM_URL", url)
    c = cfg(allow_insecure_http=True)
    with respx.mock() as router:
        router.post(f"{url}/api/tokens").respond(json=load("npm_token.json"))
        router.get(f"{url}/api/nginx/proxy-hosts").respond(json=[])
        async with make_api_client(c) as client:
            out = await NpmCollector(c, client).collect()
    assert any("plain http" in w for w in out.warnings) is warns


async def test_verify_tls_disabled_uses_own_client() -> None:
    c = cfg(verify_tls=False)
    with respx.mock() as router:
        router.post(f"{URL}/api/tokens").respond(json=load("npm_token.json"))
        router.get(f"{URL}/api/nginx/proxy-hosts").respond(json=[])
        async with make_api_client(c) as client:
            out = await NpmCollector(c, client).collect()
    assert any("verification is disabled" in w for w in out.warnings)


@pytest.mark.parametrize("url", ["http://npm.example.com:81", "http://203.0.113.5:81"])
async def test_plain_http_to_public_host_is_refused_by_default(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("NPM_URL", url)
    c = cfg()
    with respx.mock(assert_all_called=False) as router:
        tokens = router.post(f"{url}/api/tokens").respond(json=load("npm_token.json"))
        async with make_api_client(c) as client:
            with pytest.raises(CollectorError, match="allow_insecure_http"):
                await NpmCollector(c, client).collect()
        assert not tokens.called  # credentials never left the machine


async def test_plain_http_to_lan_host_needs_no_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPM_URL", "http://192.168.1.5:81")
    c = cfg()
    with respx.mock() as router:
        router.post("http://192.168.1.5:81/api/tokens").respond(json=load("npm_token.json"))
        router.get("http://192.168.1.5:81/api/nginx/proxy-hosts").respond(json=[])
        async with make_api_client(c) as client:
            out = await NpmCollector(c, client).collect()
    assert out.warnings == []
