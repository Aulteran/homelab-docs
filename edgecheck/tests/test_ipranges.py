from __future__ import annotations

import httpx
import pytest
import respx

from edgecheck.ipranges import (
    CF_IPS_V4_URL,
    CF_IPS_V6_URL,
    CloudflareRanges,
    IpClass,
    RangesError,
    classify_ip,
)
from edgecheck.probes.base import HttpResponseInfo, ProbeError, TlsInfo
from tests.conftest import FIXED_NOW, make_fake_probes, make_host
from tests.fakes import FakeHttpProbe, FakePortProbe, FakeResolver, FakeTlsProbe


def test_bundled_has_expected_counts() -> None:
    nets = CloudflareRanges.bundled().networks
    assert sum(n.version == 4 for n in nets) == 15
    assert sum(n.version == 6 for n in nets) == 7


@pytest.mark.parametrize(
    ("ip", "expected"),
    [
        ("10.1.2.3", IpClass.PRIVATE),
        ("192.168.1.1", IpClass.PRIVATE),
        ("172.16.0.1", IpClass.PRIVATE),
        ("fd00::1", IpClass.PRIVATE),
        ("100.100.1.1", IpClass.CGNAT_TAILSCALE),
        ("fd7a:115c:a1e0::1", IpClass.CGNAT_TAILSCALE),
        ("104.16.0.1", IpClass.CLOUDFLARE),
        ("2606:4700::1", IpClass.CLOUDFLARE),
        ("8.8.8.8", IpClass.PUBLIC),
        ("203.0.113.10", IpClass.PUBLIC),
        ("2001:db8::1", IpClass.PUBLIC),
        ("::1", IpClass.LOOPBACK),
        ("127.0.0.1", IpClass.LOOPBACK),
        ("169.254.1.1", IpClass.LINK_LOCAL),
        ("fe80::1", IpClass.LINK_LOCAL),
        ("not-an-ip", IpClass.INVALID),
        ("", IpClass.INVALID),
    ],
)
def test_classify_ip(ip: str, expected: IpClass) -> None:
    assert classify_ip(ip) == expected


def test_contains_and_invalid() -> None:
    cf = CloudflareRanges.bundled()
    assert cf.contains("173.245.48.1")
    assert not cf.contains("8.8.8.8")
    assert not cf.contains("garbage")
    assert not cf.contains("2001:db8::1")


def test_classify_with_custom_ranges() -> None:
    cf = CloudflareRanges(CloudflareRanges.bundled().networks[:1])
    assert classify_ip("104.16.0.1", cf) == IpClass.PUBLIC
    assert classify_ip("173.245.48.1", cf) == IpClass.CLOUDFLARE


V4 = "# header\n173.245.48.0/20\n\n103.21.244.0/22\n"
V6 = "2400:cb00::/32\n"


@respx.mock
async def test_fetch_success() -> None:
    respx.get(CF_IPS_V4_URL).respond(200, text=V4)
    respx.get(CF_IPS_V6_URL).respond(200, text=V6)
    async with httpx.AsyncClient() as client:
        cf = await CloudflareRanges.fetch(client)
    assert len(cf.networks) == 3
    assert cf.contains("2400:cb00::1")


@respx.mock
@pytest.mark.parametrize(
    ("v4", "v6"),
    [("", V6), (V4, "   \n"), ("999.1.1.0/24\n", V6), (V4, "10.0.0.0/8\n"), ("1.2.3.4/24\n", V6)],
)
async def test_fetch_rejects_bad_data(v4: str, v6: str) -> None:
    respx.get(CF_IPS_V4_URL).respond(200, text=v4)
    respx.get(CF_IPS_V6_URL).respond(200, text=v6)
    async with httpx.AsyncClient() as client:
        with pytest.raises(RangesError):
            await CloudflareRanges.fetch(client)


@respx.mock
async def test_fetch_http_errors() -> None:
    respx.get(CF_IPS_V4_URL).respond(500)
    async with httpx.AsyncClient() as client:
        with pytest.raises(RangesError, match="could not fetch"):
            await CloudflareRanges.fetch(client)


@respx.mock
async def test_fetch_or_bundled_success_and_fallback() -> None:
    respx.get(CF_IPS_V4_URL).respond(200, text=V4)
    respx.get(CF_IPS_V6_URL).respond(200, text=V6)
    async with httpx.AsyncClient() as client:
        cf, warning = await CloudflareRanges.fetch_or_bundled(client)
    assert warning is None
    assert len(cf.networks) == 3

    respx.get(CF_IPS_V4_URL).mock(side_effect=httpx.ConnectError("boom"))
    async with httpx.AsyncClient() as client:
        cf, warning = await CloudflareRanges.fetch_or_bundled(client)
    assert warning is not None
    assert "bundled" in warning
    assert len(cf.networks) == 22


async def test_fakes_record_calls() -> None:
    resolver = FakeResolver({("a.example.com", "A"): ["203.0.113.5"]}, errors=[("bad", "A")])
    assert await resolver.resolve("a.example.com", "A") == ["203.0.113.5"]
    assert await resolver.resolve("a.example.com", "AAAA") == []
    with pytest.raises(ProbeError):
        await resolver.resolve("bad", "A")
    assert len(resolver.calls) == 3

    info = TlsInfo(ok=True, protocol="TLSv1.3")
    tls = FakeTlsProbe({"a.example.com": info}, {"a.example.com": True})
    assert await tls.inspect("a.example.com", address="203.0.113.5") == info
    assert (await tls.inspect("other")).error_kind == "refused"
    assert await tls.accepts_legacy("a.example.com") is True
    assert await tls.accepts_legacy("other") is None
    assert tls.inspect_calls[0] == ("a.example.com", 443, "203.0.113.5")
    assert len(tls.legacy_calls) == 2

    known = HttpResponseInfo(url="https://a.example.com/", status=200, headers={})
    http = FakeHttpProbe({known.url: known})
    assert await http.fetch(known.url, connect_ip="203.0.113.5") == known
    missing = await http.fetch("http://a.example.com/")
    assert missing.error == "refused"
    assert missing.status is None
    assert http.calls[0]["connect_ip"] == "203.0.113.5"

    ports = FakePortProbe({("203.0.113.5", 81)})
    assert await ports.is_open("203.0.113.5", 81)
    assert not await ports.is_open("203.0.113.5", 2375)
    assert ports.calls == [("203.0.113.5", 81), ("203.0.113.5", 2375)]


def test_helpers(fake_probes: object) -> None:
    host = make_host("a.example.com", expect_proxied=True)
    assert host.proxied
    assert FIXED_NOW.year == 2026
    probes = make_fake_probes()
    assert probes.dns is not probes.tls
