"""Covers the shared conftest helpers against the real CheckContext."""

from __future__ import annotations

import pytest

from edgecheck.checks.base import CheckContext
from edgecheck.models import DnsRecord
from tests.conftest import FIXED_NOW, make_config, make_ctx, make_fake_probes, make_host
from tests.fakes import FakeResolver


def test_make_ctx_defaults() -> None:
    ctx = make_ctx()
    assert isinstance(ctx, CheckContext)
    assert ctx.now == FIXED_NOW
    assert ctx.probe_enabled is True
    assert ctx.inventory.hosts == {}
    assert ctx.cf.contains("104.16.0.1")
    assert ctx.config.domains == ["example.com"]


def test_make_ctx_overrides() -> None:
    host = make_host("a.example.com")
    probes = make_fake_probes()
    cfg = make_config(policy={"home_ips": ["192.0.2.1"]})
    ctx = make_ctx([host], probes=probes, config=cfg, probe_enabled=False)
    assert ctx.inventory.hosts == {"a.example.com": host}
    assert ctx.probes is probes
    assert ctx.config is cfg
    assert ctx.probe_enabled is False


def test_make_host_sources_from_records() -> None:
    rec = DnsRecord(name="a.example.com", type="A", content="192.0.2.1", source="cloudflare")
    host = make_host("a.example.com", records=[rec], expect_proxied=True)
    assert host.sources == {"cloudflare"}
    assert host.proxied is True


def test_fake_probes_fixture(fake_probes: object) -> None:
    assert fake_probes is not None


async def test_public_ips_v4_first_dedup_and_memoized() -> None:
    dns = FakeResolver(
        {
            ("a.example.com", "A"): ["192.0.2.1", "192.0.2.1", "192.0.2.2"],
            ("a.example.com", "AAAA"): ["2001:db8::1"],
        }
    )
    host = make_host("a.example.com")
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns))
    first = await ctx.public_ips(host)
    assert first == ["192.0.2.1", "192.0.2.2", "2001:db8::1"]
    first.append("tamper")
    assert await ctx.public_ips(host) == ["192.0.2.1", "192.0.2.2", "2001:db8::1"]
    assert sorted(dns.calls) == [("a.example.com", "A"), ("a.example.com", "AAAA")]


async def test_public_ips_empty_is_memoized() -> None:
    dns = FakeResolver()
    host = make_host("none.example.com")
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns))
    assert await ctx.public_ips(host) == []
    assert await ctx.public_ips(host) == []
    assert len(dns.calls) == 2


async def test_public_ips_propagates_probe_error() -> None:
    from edgecheck.probes.base import ProbeError

    dns = FakeResolver(errors=[("bad.example.com", "A")])
    host = make_host("bad.example.com")
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns))
    with pytest.raises(ProbeError):
        await ctx.public_ips(host)
