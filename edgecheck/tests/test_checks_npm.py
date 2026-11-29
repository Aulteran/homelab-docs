from __future__ import annotations

from datetime import timedelta
from typing import Any

from edgecheck.checks.npm import (
    NpmAdminExposed,
    NpmCertExpiry,
    NpmNoBlockExploits,
    NpmNoHsts,
    NpmSslNotForced,
)
from edgecheck.models import Host, ProxyHost, Severity
from edgecheck.probes.base import HttpResponseInfo
from tests.conftest import FIXED_NOW, make_ctx, make_fake_probes, make_host
from tests.fakes import FakeHttpProbe, FakeResolver

NAME = "app.example.com"
ORIGIN = "203.0.113.10"


def ph(id: int = 1, **kw: Any) -> ProxyHost:
    base: dict[str, Any] = {
        "id": id,
        "domain_names": [NAME],
        "forward_scheme": "http",
        "forward_host": "192.168.1.5",
        "forward_port": 8080,
        "certificate_id": 3,
        "ssl_forced": True,
        "hsts_enabled": True,
        "block_exploits": True,
    }
    return ProxyHost(**{**base, **kw})


def host(*phs: ProxyHost) -> Host:
    return make_host(NAME, proxy_hosts=list(phs))


async def test_ssl_not_forced() -> None:
    h = host(
        ph(1),
        ph(2, ssl_forced=False),
        ph(3, certificate_id=0, ssl_forced=False),
        ph(4, ssl_forced=False, enabled=False),
    )
    out = await NpmSslNotForced().run(h, make_ctx([h]))
    assert [(f.key, f.severity) for f in out] == [("2", Severity.MEDIUM), ("3", Severity.MEDIUM)]
    assert "no SSL certificate" in out[1].message
    assert "'Force SSL' is off" in out[0].message


async def test_block_exploits() -> None:
    h = host(ph(1), ph(2, block_exploits=False), ph(3, block_exploits=False, enabled=False))
    out = await NpmNoBlockExploits().run(h, make_ctx([h]))
    assert [(f.key, f.severity) for f in out] == [("2", Severity.LOW)]


async def test_no_hsts_requires_cert_and_enabled() -> None:
    h = host(
        ph(1),
        ph(2, hsts_enabled=False),
        ph(3, hsts_enabled=False, certificate_id=0),
        ph(4, hsts_enabled=False, enabled=False),
    )
    out = await NpmNoHsts().run(h, make_ctx([h]))
    assert [f.key for f in out] == ["2"]
    assert out[0].severity is Severity.LOW


async def test_host_without_proxy_hosts_is_clean() -> None:
    h = make_host(NAME)
    ctx = make_ctx([h])
    for check in (NpmSslNotForced(), NpmNoBlockExploits(), NpmNoHsts(), NpmCertExpiry()):
        assert await check.run(h, ctx) == []
    assert await NpmAdminExposed().run(h, ctx) == []


async def test_admin_port_and_access_list_downgrade() -> None:
    h = host(
        ph(1, forward_port=8080),
        ph(2, forward_port=81),
        ph(3, forward_port=9443, access_list_id=7),
        ph(4, forward_port=2375, enabled=False),
    )
    out = await NpmAdminExposed().run(h, make_ctx([h], probe_enabled=False))
    assert [(f.key, f.severity) for f in out] == [
        ("port:2", Severity.HIGH),
        ("port:3", Severity.LOW),
    ]
    assert "access list" in out[1].message


async def test_admin_ports_all_flagged() -> None:
    for port in (81, 8006, 9000, 9443, 2375):
        h = host(ph(1, forward_port=port))
        assert len(await NpmAdminExposed().run(h, make_ctx([h], probe_enabled=False))) == 1


def _probe_ctx(h: Host, body: str, *, dns: bool = True) -> tuple[Any, FakeHttpProbe]:
    http = FakeHttpProbe(
        {
            f"https://{NAME}/": HttpResponseInfo(
                url=f"https://{NAME}/", status=200, headers={}, body_snippet=body
            )
        }
    )
    resolver = FakeResolver({(NAME, "A"): [ORIGIN]} if dns else {})
    return make_ctx([h], probes=make_fake_probes(dns=resolver, http=http)), http


async def test_admin_title_detected_by_probe() -> None:
    h = host(ph(1))
    ctx, http = _probe_ctx(h, "<html><TITLE>Nginx Proxy Manager</title>")
    (f,) = await NpmAdminExposed().run(h, ctx)
    assert f.key == "title"
    assert f.severity is Severity.HIGH
    assert http.calls == [
        {"url": f"https://{NAME}/", "connect_ip": ORIGIN, "follow_redirects": False}
    ]


async def test_admin_title_absent_and_unresolvable_and_no_probe() -> None:
    h = host(ph(1))
    ctx, _ = _probe_ctx(h, "<title>My app</title>")
    assert await NpmAdminExposed().run(h, ctx) == []
    ctx, http = _probe_ctx(h, "<title>Nginx Proxy Manager</title>", dns=False)
    assert await NpmAdminExposed().run(h, ctx) == []
    assert http.calls == []
    ctx, http = _probe_ctx(h, "<title>Nginx Proxy Manager</title>")
    ctx.probe_enabled = False
    assert await NpmAdminExposed().run(h, ctx) == []
    assert http.calls == []


async def test_admin_probe_skipped_when_no_enabled_proxy_host() -> None:
    h = host(ph(1, enabled=False))
    ctx, http = _probe_ctx(h, "<title>Nginx Proxy Manager</title>")
    assert await NpmAdminExposed().run(h, ctx) == []
    assert http.calls == []


async def test_cert_expiry_thresholds() -> None:
    def days(n: int, **kw: Any) -> ProxyHost:
        return ph(n, cert_expires=FIXED_NOW + timedelta(days=n, hours=1), **kw)

    h = host(days(21), days(20), days(7), days(6), days(30, enabled=False), ph(99))
    out = await NpmCertExpiry().run(h, make_ctx([h]))
    assert [(f.key, f.severity) for f in out] == [
        ("6", Severity.HIGH),
        ("7", Severity.MEDIUM),
        ("20", Severity.MEDIUM),
    ]


async def test_cert_expired_and_naive_datetime() -> None:
    naive = (FIXED_NOW - timedelta(days=2)).replace(tzinfo=None)
    h = host(ph(1, cert_expires=naive, cert_name="wild"))
    (f,) = await NpmCertExpiry().run(h, make_ctx([h]))
    assert f.severity is Severity.HIGH
    assert "has expired" in f.message
    assert "'wild'" in f.message
