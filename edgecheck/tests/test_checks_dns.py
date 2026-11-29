from __future__ import annotations

from collections.abc import Mapping

import pytest

from edgecheck.checks.dns import OriginExposed, PrivateIpPublished
from edgecheck.models import DnsRecord, Finding, Host, Severity
from edgecheck.probes.base import ProbeError
from tests.conftest import make_config, make_ctx, make_fake_probes, make_host
from tests.fakes import FakeResolver

ORIGIN = "203.0.113.10"
CF_IP = "104.16.0.1"


def rec(name: str, content: str, *, type: str = "A", proxied: bool | None = False) -> DnsRecord:
    return DnsRecord(name=name, type=type, content=content, proxied=proxied, source="cloudflare")


def host_with(name: str, *records: DnsRecord, expect_proxied: bool | None = None) -> Host:
    return make_host(name, records=list(records), expect_proxied=expect_proxied)


def resolver(name: str, **answers: list[str]) -> FakeResolver:
    return FakeResolver({(name, t): ips for t, ips in answers.items()})


async def origin(
    host: Host,
    *,
    dns: FakeResolver | None = None,
    probe: bool = True,
    policy: Mapping[str, object] | None = None,
) -> list[Finding]:
    cfg = make_config(policy=dict(policy)) if policy else make_config()
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns), config=cfg, probe_enabled=probe)
    return await OriginExposed().run(host, ctx)


async def private(
    host: Host, *, dns: FakeResolver | None = None, probe: bool = True
) -> list[Finding]:
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns), probe_enabled=probe)
    return await PrivateIpPublished().run(host, ctx)


# ---- ORIGIN_EXPOSED ----------------------------------------------------------------


async def test_proxied_record_passes() -> None:
    h = host_with("app.example.com", rec("app.example.com", CF_IP, proxied=True))
    assert await origin(h, dns=resolver("app.example.com", A=[CF_IP])) == []


async def test_dns_only_record_to_cloudflare_range_passes() -> None:
    h = host_with("app.example.com", rec("app.example.com", CF_IP))
    assert await origin(h, probe=False) == []


async def test_unproxied_public_ip_fails() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN))
    (f,) = await origin(h, probe=False)
    assert f.check_id == "ORIGIN_EXPOSED"
    assert f.severity is Severity.HIGH
    assert f.key == ORIGIN
    assert ORIGIN in f.message
    assert "Enable the orange-cloud proxy in Cloudflare DNS" in f.message
    assert f.evidence["record"] == "A app.example.com"


async def test_unproxied_aaaa_fails() -> None:
    h = host_with("app.example.com", rec("app.example.com", "2001:db8::1", type="AAAA"))
    (f,) = await origin(h, probe=False)
    assert f.key == "2001:db8::1"


async def test_unknown_proxied_state_is_not_flagged_from_records() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN, proxied=None))
    assert await origin(h, probe=False) == []


async def test_allowed_ip_passes() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN))
    assert await origin(h, probe=False, policy={"allowed_public_ips": [ORIGIN]}) == []


async def test_allowed_ip_ignored_in_resolution_too() -> None:
    h = host_with("app.example.com", expect_proxied=True)
    dns = resolver("app.example.com", A=[ORIGIN])
    assert await origin(h, dns=dns, policy={"allowed_public_ips": [ORIGIN]}) == []


async def test_home_ip_is_critical() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN))
    (f,) = await origin(h, probe=False, policy={"home_ips": [ORIGIN]})
    assert f.severity is Severity.CRITICAL
    assert "home" not in f.message.lower()  # message must not reveal the IP is a home IP
    assert "IP policy" in f.message


async def test_home_ip_from_env_is_critical(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDGECHECK_HOME_IPS", f"198.51.100.9, {ORIGIN}")
    h = host_with("app.example.com", rec("app.example.com", ORIGIN))
    (f,) = await origin(h, probe=False)
    assert f.severity is Severity.CRITICAL


async def test_proxied_but_resolves_to_origin_fails() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN, proxied=True))
    dns = resolver("app.example.com", A=[CF_IP, ORIGIN])
    (f,) = await origin(h, dns=dns)
    assert f.key == ORIGIN
    assert f.evidence["via"] == "resolution"
    assert "resolves to origin IP" in f.message


async def test_expect_proxied_static_host_resolving_to_origin_fails() -> None:
    h = host_with("app.example.com", expect_proxied=True)
    (f,) = await origin(h, dns=resolver("app.example.com", AAAA=["2001:db8::5"]))
    assert f.key == "2001:db8::5"


async def test_resolution_skipped_without_probe() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN, proxied=True))
    dns = resolver("app.example.com", A=[ORIGIN])
    assert await origin(h, dns=dns, probe=False) == []
    assert dns.calls == []


async def test_ddns_cname_fails() -> None:
    h = host_with(
        "media.example.com",
        rec("media.example.com", "home.ddns.example.net", type="CNAME", proxied=False),
    )
    (f,) = await origin(h, dns=resolver("media.example.com", A=[ORIGIN]))
    assert f.key == ORIGIN
    assert "home.ddns.example.net" in f.message
    assert f.evidence["record"] == "CNAME media.example.com -> home.ddns.example.net"


async def test_ddns_cname_home_ip_critical() -> None:
    h = host_with(
        "media.example.com",
        rec("media.example.com", "home.ddns.example.net", type="CNAME", proxied=False),
    )
    (f,) = await origin(
        h, dns=resolver("media.example.com", A=[ORIGIN]), policy={"home_ips": [ORIGIN]}
    )
    assert f.severity is Severity.CRITICAL


async def test_ddns_cname_resolving_to_cloudflare_passes() -> None:
    h = host_with(
        "media.example.com",
        rec("media.example.com", "x.example.net", type="CNAME", proxied=False),
    )
    assert await origin(h, dns=resolver("media.example.com", A=[CF_IP])) == []


async def test_proxied_cname_not_treated_as_ddns() -> None:
    h = host_with(
        "www.example.com", rec("www.example.com", "app.example.com", type="CNAME", proxied=True)
    )
    assert await origin(h, dns=resolver("www.example.com", A=[CF_IP])) == []


async def test_unproxied_a_record_not_double_reported_by_resolution() -> None:
    h = host_with("app.example.com", rec("app.example.com", ORIGIN))
    dns = resolver("app.example.com", A=[ORIGIN])
    findings = await origin(h, dns=dns)
    assert [f.key for f in findings] == [ORIGIN]


async def test_private_ip_not_origin_exposed() -> None:
    h = host_with("lan.example.com", rec("lan.example.com", "192.168.1.5"))
    assert await origin(h, dns=resolver("lan.example.com", A=["192.168.1.5"])) == []


async def test_wildcard_records_checked_but_not_resolved() -> None:
    h = host_with("*.example.com", rec("*.example.com", ORIGIN))
    dns = FakeResolver()
    (f,) = await origin(h, dns=dns)
    assert f.host == "*.example.com"
    assert dns.calls == []


async def test_wildcard_proxied_is_clean_and_unresolved() -> None:
    h = host_with("*.example.com", rec("*.example.com", ORIGIN, proxied=True))
    dns = FakeResolver()
    assert await origin(h, dns=dns) == []
    assert dns.calls == []


async def test_underscore_host_not_resolved() -> None:
    h = host_with("_dmarc.example.com", expect_proxied=True)
    dns = FakeResolver()
    assert await origin(h, dns=dns) == []
    assert dns.calls == []


async def test_findings_sorted_and_deduped() -> None:
    h = host_with(
        "app.example.com",
        rec("app.example.com", "203.0.113.20"),
        rec("app.example.com", "203.0.113.20"),
        rec("app.example.com", "203.0.113.10"),
    )
    assert [f.key for f in await origin(h, probe=False)] == ["203.0.113.10", "203.0.113.20"]


async def test_resolver_error_propagates() -> None:
    h = host_with("app.example.com", expect_proxied=True)
    dns = FakeResolver(errors=[("app.example.com", "A")])
    with pytest.raises(ProbeError):
        await origin(h, dns=dns)


# ---- PRIVATE_IP_PUBLISHED ----------------------------------------------------------


@pytest.mark.parametrize(
    ("ip", "type"),
    [
        ("10.0.0.5", "A"),
        ("172.16.4.1", "A"),
        ("192.168.1.10", "A"),
        ("100.100.1.1", "A"),
        ("127.0.0.1", "A"),
        ("169.254.1.1", "A"),
        ("fc00::1", "AAAA"),
        ("fe80::1", "AAAA"),
        ("fd7a:115c:a1e0::1", "AAAA"),
    ],
)
async def test_private_record_flagged(ip: str, type: str) -> None:
    h = host_with("lan.example.com", rec("lan.example.com", ip, type=type, proxied=False))
    (f,) = await private(h, probe=False)
    assert f.check_id == "PRIVATE_IP_PUBLISHED"
    assert f.severity is Severity.MEDIUM
    assert f.key == ip
    assert ip in f.message


async def test_public_and_cf_records_not_private() -> None:
    h = host_with("a.example.com", rec("a.example.com", ORIGIN), rec("a.example.com", CF_IP))
    assert await private(h, probe=False) == []


async def test_private_resolution_flagged() -> None:
    h = host_with("a.example.com", expect_proxied=False)
    (f,) = await private(h, dns=resolver("a.example.com", A=["10.1.2.3"]))
    assert f.evidence["via"] == "resolution"


async def test_private_resolution_skipped_without_probe() -> None:
    h = host_with("a.example.com")
    dns = resolver("a.example.com", A=["10.1.2.3"])
    assert await private(h, dns=dns, probe=False) == []
    assert dns.calls == []


async def test_private_record_and_resolution_deduped() -> None:
    h = host_with("a.example.com", rec("a.example.com", "10.1.2.3"))
    findings = await private(h, dns=resolver("a.example.com", A=["10.1.2.3", "10.1.2.4"]))
    assert [f.key for f in findings] == ["10.1.2.3", "10.1.2.4"]


async def test_private_wildcard_record_flagged_without_resolution() -> None:
    h = host_with("*.example.com", rec("*.example.com", "10.0.0.1"))
    dns = FakeResolver()
    assert len(await private(h, dns=dns)) == 1
    assert dns.calls == []


async def test_cname_records_ignored_by_private_check() -> None:
    h = host_with("a.example.com", rec("a.example.com", "10.0.0.1", type="CNAME"))
    assert await private(h, probe=False) == []


async def test_private_ip_reported_only_by_private_check() -> None:
    h = host_with("lan.example.com", rec("lan.example.com", "192.168.1.5"))
    dns = resolver("lan.example.com", A=["192.168.1.5"])
    assert await origin(h, dns=dns) == []
    assert len(await private(h, dns=dns)) == 1


async def test_invalid_address_content_ignored() -> None:
    h = host_with("a.example.com", rec("a.example.com", "not-an-ip"))
    assert await origin(h, probe=False) == []
    assert await private(h, probe=False) == []
