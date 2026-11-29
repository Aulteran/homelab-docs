from __future__ import annotations

import pytest

from edgecheck.checks.base import REGISTRY, SkipCheck
from edgecheck.checks.http import BannerLeak, HttpsRedirect, SecurityHeaders
from edgecheck.models import Finding, Severity
from edgecheck.probes.base import HttpResponseInfo
from tests.conftest import make_ctx, make_fake_probes, make_host
from tests.fakes import FakeHttpProbe, FakeResolver

NAME = "app.example.com"
IP = "203.0.113.10"
HTTP_URL = f"http://{NAME}/"
HTTPS_URL = f"https://{NAME}/"

GOOD = {
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "content-security-policy": "default-src 'self'",
}


def resp(
    url: str = HTTPS_URL,
    status: int | None = 200,
    headers: dict[str, str] | None = None,
    *,
    location: str | None = None,
    error: str | None = None,
) -> HttpResponseInfo:
    return HttpResponseInfo(
        url=url, status=status, headers=headers or {}, location=location, error=error
    )


async def run(check, http: FakeHttpProbe, *, ips: list[str] | None = None) -> list[Finding]:  # type: ignore[no-untyped-def]
    host = make_host(NAME)
    dns = FakeResolver({(NAME, "A"): [IP] if ips is None else ips})
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns, http=http))
    return await check.run(host, ctx)


def https(headers: dict[str, str], **kw) -> FakeHttpProbe:  # type: ignore[no-untyped-def]
    return FakeHttpProbe({HTTPS_URL: resp(headers=headers, **kw)})


def keys(findings: list[Finding]) -> dict[str, Severity]:
    return {f.key: f.severity for f in findings}


# ---- HTTPS_REDIRECT ---------------------------------------------------------------


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redirect_ok(status: int) -> None:
    http = FakeHttpProbe({HTTP_URL: resp(HTTP_URL, status, location=f"https://{NAME}/")})
    assert await run(HttpsRedirect(), http) == []
    assert http.calls == [{"url": HTTP_URL, "connect_ip": IP, "follow_redirects": False}]


async def test_redirect_refused_passes() -> None:
    assert await run(HttpsRedirect(), FakeHttpProbe()) == []


@pytest.mark.parametrize(
    ("status", "location"),
    [(200, None), (301, "http://app.example.com/x"), (302, None), (303, "https://x/")],
)
async def test_redirect_bad(status: int, location: str | None) -> None:
    http = FakeHttpProbe({HTTP_URL: resp(HTTP_URL, status, location=location)})
    findings = await run(HttpsRedirect(), http)
    assert [f.severity for f in findings] == [Severity.MEDIUM]
    assert findings[0].check_id == "HTTPS_REDIRECT"


async def test_redirect_timeout_and_no_ip_skip() -> None:
    with pytest.raises(SkipCheck):
        await run(HttpsRedirect(), FakeHttpProbe({HTTP_URL: resp(HTTP_URL, None, error="timeout")}))
    with pytest.raises(SkipCheck):
        await run(HttpsRedirect(), FakeHttpProbe(), ips=[])


# ---- SECURITY_HEADERS -------------------------------------------------------------


async def test_headers_all_good() -> None:
    http = https(GOOD)
    assert await run(SecurityHeaders(), http) == []
    assert http.calls == [{"url": HTTPS_URL, "connect_ip": IP, "follow_redirects": False}]


async def test_headers_all_missing() -> None:
    assert keys(await run(SecurityHeaders(), https({}))) == {
        "strict-transport-security": Severity.MEDIUM,
        "x-content-type-options": Severity.LOW,
        "x-frame-options": Severity.LOW,
        "referrer-policy": Severity.LOW,
        "content-security-policy": Severity.INFO,
    }


@pytest.mark.parametrize(
    ("hsts", "expected"),
    [
        ("max-age=15552000", None),
        ("max-age=15551999", Severity.LOW),
        ("max-age=0", Severity.LOW),
        ("includeSubDomains", Severity.LOW),
        ('max-age="31536000"', None),
    ],
)
async def test_hsts_max_age(hsts: str, expected: Severity | None) -> None:
    found = keys(await run(SecurityHeaders(), https({**GOOD, "strict-transport-security": hsts})))
    assert found.get("strict-transport-security") == expected


async def test_frame_ancestors_satisfies_frame_protection() -> None:
    h = {k: v for k, v in GOOD.items() if k != "x-frame-options"}
    h["content-security-policy"] = "default-src 'self'; frame-ancestors 'none'"
    assert await run(SecurityHeaders(), https(h)) == []
    h["content-security-policy"] = "default-src 'self'"
    assert keys(await run(SecurityHeaders(), https(h))) == {"x-frame-options": Severity.LOW}


async def test_nosniff_must_match() -> None:
    found = keys(await run(SecurityHeaders(), https({**GOOD, "x-content-type-options": "other"})))
    assert found == {"x-content-type-options": Severity.LOW}


async def test_headers_skip_cases() -> None:
    for http in (
        https({}, status=503),
        FakeHttpProbe({HTTPS_URL: resp(status=None, error="tls")}),
        FakeHttpProbe(),
    ):
        with pytest.raises(SkipCheck):
            await run(SecurityHeaders(), http)
    with pytest.raises(SkipCheck, match="does not resolve publicly"):
        await run(SecurityHeaders(), https(GOOD), ips=[])


async def test_headers_4xx_still_checked() -> None:
    assert "strict-transport-security" in keys(await run(SecurityHeaders(), https({}, status=404)))


# ---- BANNER_LEAK ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("server", "leaks"),
    [
        ("cloudflare", False),
        ("nginx", False),
        ("nginx/1.25.3", True),
        ("Apache/2.4.58 (Debian)", True),
    ],
)
async def test_server_banner(server: str, leaks: bool) -> None:
    findings = await run(BannerLeak(), https({"server": server}))
    assert keys(findings) == ({"server": Severity.LOW} if leaks else {})


async def test_powered_by_headers() -> None:
    headers = {
        "x-powered-by": "Express",
        "x-aspnet-version": "4.0.30319",
        "x-aspnetmvc-version": "5.2",
    }
    assert set(keys(await run(BannerLeak(), https(headers)))) == set(headers)


async def test_banner_skips_and_reuses_fetch_url() -> None:
    with pytest.raises(SkipCheck):
        await run(BannerLeak(), FakeHttpProbe())
    http = https({"server": "nginx/1.2"}, status=500)
    assert len(await run(BannerLeak(), http)) == 1  # 5xx still inspected


def test_registered_and_metadata() -> None:
    for cid in (
        "TLS_EXPIRY",
        "TLS_INVALID",
        "TLS_LEGACY_PROTOCOL",
        "HTTPS_REDIRECT",
        "SECURITY_HEADERS",
        "BANNER_LEAK",
    ):
        assert REGISTRY[cid].needs_probe is True
