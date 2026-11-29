from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from edgecheck.collectors.base import CollectorError, build_collectors, make_api_client
from edgecheck.collectors.cloudflare import CloudflareCollector
from edgecheck.collectors.npm import NpmCollector
from edgecheck.collectors.static import StaticCollector
from edgecheck.redact import clear_secrets
from tests.conftest import make_config

FIX = Path(__file__).parent / "fixtures"
API = "https://api.cloudflare.com/client/v4"
TOKEN = "cf-test-token-XXXX"


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text())


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_secrets()
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    yield
    clear_secrets()


def _mock_ok(router: respx.MockRouter) -> None:
    router.get(f"{API}/zones", params={"per_page": "50", "page": "1"}).respond(
        json=load("cf_zones.json")
    )
    dns = router.get(f"{API}/zones/zone-example-com/dns_records")
    dns.side_effect = [
        httpx.Response(200, json=load("cf_dns_p1.json")),
        httpx.Response(200, json=load("cf_dns_p2.json")),
    ]


async def test_pagination_and_filtering() -> None:
    cfg = make_config()
    with respx.mock(assert_all_called=True) as router:
        _mock_ok(router)
        async with make_api_client(cfg) as client:
            out = await CloudflareCollector(cfg, client).collect()
        auth = {r.request.headers["authorization"] for r in router.calls}
    assert auth == {f"Bearer {TOKEN}"}
    # example.net zone is not requested; TXT/MX dropped
    assert len(out.records) == 6
    assert {r.type for r in out.records} == {"A", "AAAA", "CNAME"}
    app = next(r for r in out.records if r.content == "203.0.113.11")
    assert app.name == "app.example.com" and app.proxied is True and app.zone == "example.com"
    cname = next(r for r in out.records if r.type == "CNAME")
    assert cname.content == "home.example.net" and cname.proxied is False
    assert out.warnings == []


async def test_explicit_zones_and_missing_zone_warning() -> None:
    cfg = make_config(sources={"cloudflare": {"zones": ["example.com", "nope.example.com"]}})
    with respx.mock() as router:
        _mock_ok(router)
        async with make_api_client(cfg) as client:
            out = await CloudflareCollector(cfg, client).collect()
    assert len(out.records) == 6
    assert any("nope.example.com" in w for w in out.warnings)


async def test_no_matching_zone_warns() -> None:
    cfg = make_config(domains=["example.org"])
    with respx.mock() as router:
        router.get(f"{API}/zones").respond(json=load("cf_zones.json"))
        async with make_api_client(cfg) as client:
            out = await CloudflareCollector(cfg, client).collect()
    assert out.records == [] and "no zones matched" in out.warnings[0]


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failure_hides_token(status: int, caplog: pytest.LogCaptureFixture) -> None:
    cfg = make_config()
    caplog.set_level(logging.DEBUG)
    with respx.mock() as router:
        router.get(f"{API}/zones").respond(status, json={"success": False, "errors": []})
        async with make_api_client(cfg) as client:
            with pytest.raises(CollectorError) as ei:
                await CloudflareCollector(cfg, client).collect()
    assert "rejected the token" in str(ei.value)
    assert TOKEN not in str(ei.value) and TOKEN not in repr(ei.value)
    assert TOKEN not in caplog.text


async def test_success_false_joins_errors() -> None:
    cfg = make_config()
    body = {"success": False, "errors": [{"code": 1, "message": "bad"}, {"message": "worse"}]}
    with respx.mock() as router:
        router.get(f"{API}/zones").respond(200, json=body)
        async with make_api_client(cfg) as client:
            with pytest.raises(CollectorError, match="bad; worse"):
                await CloudflareCollector(cfg, client).collect()


async def test_non_json_and_http_error() -> None:
    cfg = make_config()
    with respx.mock() as router:
        router.get(f"{API}/zones").respond(502, text="<html>")
        async with make_api_client(cfg) as client:
            with pytest.raises(CollectorError, match="unexpected response"):
                await CloudflareCollector(cfg, client).collect()
    with respx.mock() as router:
        router.get(f"{API}/zones").respond(500, json={"success": True, "errors": []})
        async with make_api_client(cfg) as client:
            with pytest.raises(CollectorError, match="HTTP 500"):
                await CloudflareCollector(cfg, client).collect()


async def test_network_error_is_redacted() -> None:
    cfg = make_config()
    with respx.mock() as router:
        router.get(f"{API}/zones").mock(side_effect=httpx.ConnectError(f"boom {TOKEN}"))
        async with make_api_client(cfg) as client:
            with pytest.raises(CollectorError) as ei:
                await CloudflareCollector(cfg, client).collect()
    assert TOKEN not in str(ei.value) and "ConnectError" in str(ei.value)
    assert ei.value.__cause__ is None


async def test_missing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN")
    cfg = make_config()
    async with make_api_client(cfg) as client:
        with pytest.raises(CollectorError, match="CLOUDFLARE_API_TOKEN"):
            await CloudflareCollector(cfg, client).collect()


async def test_api_client_settings() -> None:
    cfg = make_config(scan={"timeout": 3.0})
    async with make_api_client(cfg) as client:
        assert client.headers["user-agent"].startswith("edgecheck/")
        assert client.timeout.read == 3.0
        assert not client.follow_redirects


async def test_build_collectors_selection() -> None:
    cfg = make_config(
        sources={
            "cloudflare": {"enabled": True},
            "npm": {"enabled": True},
            "static": {"hosts": [{"name": "a.example.com"}]},
        }
    )
    async with make_api_client(cfg) as client:
        kinds = [type(c) for c in build_collectors(cfg, client)]
    assert kinds == [CloudflareCollector, NpmCollector, StaticCollector]
    cfg2 = make_config(sources={"cloudflare": {"enabled": False}})
    async with make_api_client(cfg2) as client:
        assert build_collectors(cfg2, client) == []
