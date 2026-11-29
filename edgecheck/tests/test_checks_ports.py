from __future__ import annotations

import asyncio

import pytest

from edgecheck.checks.base import SkipCheck
from edgecheck.checks.ports import MAX_CONCURRENCY, RISKY_PORTS, RiskyPortOpen
from edgecheck.config import EdgecheckConfig
from edgecheck.models import DnsRecord, Host, Severity
from edgecheck.probes.base import ProbeError
from tests.conftest import make_config, make_ctx, make_fake_probes, make_host
from tests.fakes import FakePortProbe

PUB = "203.0.113.10"
PUB2 = "198.51.100.7"
PORTS = (81, 2375, 8006, 9000, 9443)


def rec(name: str, ip: str, *, proxied: bool | None = False, type: str = "A") -> DnsRecord:
    return DnsRecord(name=name, type=type, content=ip, proxied=proxied, source="cloudflare")


def h(name: str, *recs: DnsRecord) -> Host:
    return make_host(name, records=list(recs))


def expected(*ips: str) -> list[tuple[str, int]]:
    return [(ip, p) for ip in ips for p in PORTS]


async def scan(
    hosts: list[Host],
    ports: FakePortProbe,
    *,
    config: EdgecheckConfig | None = None,
    probe: bool = True,
) -> list:  # type: ignore[type-arg]
    ctx = make_ctx(hosts, probes=make_fake_probes(ports=ports), config=config, probe_enabled=probe)
    return await RiskyPortOpen().run_inventory(ctx)


def test_metadata_and_fixed_ports() -> None:
    assert RiskyPortOpen.opt_in is True
    assert RiskyPortOpen.severity is Severity.HIGH
    assert RISKY_PORTS == {
        81: "NPM admin",
        2375: "Docker API (unauthenticated)",
        8006: "Proxmox VE",
        9000: "Portainer",
        9443: "Portainer HTTPS",
    }


def test_port_list_not_configurable() -> None:
    for key in ("ports", "risky_ports", "scan_ports"):
        with pytest.raises(ValueError, match="Extra inputs"):
            make_config(scan={key: [22]})
        with pytest.raises(ValueError, match="Extra inputs"):
            make_config(checks={key: [22]})
    assert not any("port" in f for f in EdgecheckConfig.model_fields)


async def test_only_fixed_ports_probed() -> None:
    fake = FakePortProbe()
    await scan([h("a.example.com", rec("a.example.com", PUB))], fake)
    assert sorted(fake.calls) == expected(PUB)


async def test_open_ports_become_findings() -> None:
    fake = FakePortProbe({(PUB, 2375), (PUB, 8006)})
    out = await scan(
        [
            h("b.example.com", rec("b.example.com", PUB)),
            h("a.example.com", rec("a.example.com", PUB)),
        ],
        fake,
    )
    assert [(f.key, f.severity, f.host) for f in out] == [
        (f"{PUB}:2375", Severity.CRITICAL, "a.example.com"),
        (f"{PUB}:8006", Severity.HIGH, "a.example.com"),
    ]
    assert out[1].evidence["hosts"] == "a.example.com,b.example.com"
    assert "Proxmox VE" in out[1].message


async def test_closed_everything_is_clean() -> None:
    assert await scan([h("a.example.com", rec("a.example.com", PUB))], FakePortProbe()) == []


async def test_never_targets_proxied_or_unknown_proxy_state() -> None:
    fake = FakePortProbe()
    hosts = [
        h("a.example.com", rec("a.example.com", PUB, proxied=True)),
        h("b.example.com", rec("b.example.com", PUB2, proxied=None)),
    ]
    await scan(hosts, fake)
    assert fake.calls == []


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.5",
        "192.168.1.1",
        "172.16.0.9",
        "100.100.1.1",
        "100.64.0.1",
        "127.0.0.1",
        "169.254.1.1",
        "fd00::1",
        "fd7a:115c:a1e0::1",
        "::1",
        "fe80::1",
        "104.16.0.1",
        "2606:4700::1",
        "not-an-ip",
    ],
)
async def test_never_targets_non_public_ips(ip: str) -> None:
    fake = FakePortProbe()
    type_ = "AAAA" if ":" in ip else "A"
    await scan([h("a.example.com", rec("a.example.com", ip, type=type_))], fake)
    assert fake.calls == []


async def test_never_targets_allowed_public_ips() -> None:
    fake = FakePortProbe()
    cfg = make_config(policy={"allowed_public_ips": [PUB, "2001:db8:0:0::5"]})
    hosts = [
        h("a.example.com", rec("a.example.com", PUB)),
        h("b.example.com", rec("b.example.com", "2001:db8::5", type="AAAA")),
        h("c.example.com", rec("c.example.com", PUB2)),
    ]
    await scan(hosts, fake, config=cfg)
    assert {ip for ip, _ in fake.calls} == {PUB2}


async def test_never_targets_ips_outside_inventory() -> None:
    fake = FakePortProbe({(PUB2, 81)})
    out = await scan([h("a.example.com", rec("a.example.com", PUB))], fake)
    assert out == []
    assert {ip for ip, _ in fake.calls} == {PUB}


async def test_cname_and_other_records_ignored() -> None:
    fake = FakePortProbe()
    cname = DnsRecord(
        name="a.example.com", type="CNAME", content=PUB, proxied=False, source="cloudflare"
    )
    await scan([h("a.example.com", cname)], fake)
    assert fake.calls == []


async def test_each_ip_port_once_when_shared_and_duplicated() -> None:
    fake = FakePortProbe()
    hosts = [
        h("a.example.com", rec("a.example.com", PUB), rec("a.example.com", PUB)),
        h("b.example.com", rec("b.example.com", PUB), rec("b.example.com", "203.0.113.010")),
        h("c.example.com", rec("c.example.com", PUB2)),
    ]
    await scan(hosts, fake)
    assert len(fake.calls) == len(set(fake.calls)) == len(PORTS) * 2
    assert sorted(fake.calls) == sorted(expected(PUB, PUB2))


async def test_ipv6_normalized_and_deduped() -> None:
    fake = FakePortProbe()
    hosts = [
        h("a.example.com", rec("a.example.com", "2001:DB8:0::1", type="AAAA")),
        h("b.example.com", rec("b.example.com", "2001:db8::1", type="AAAA")),
    ]
    await scan(hosts, fake)
    assert {ip for ip, _ in fake.calls} == {"2001:db8::1"}
    assert len(fake.calls) == len(PORTS)


async def test_concurrency_never_exceeds_four() -> None:
    state = {"now": 0, "max": 0}

    class Slow(FakePortProbe):
        async def is_open(self, ip: str, port: int) -> bool:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
            await asyncio.sleep(0.01)
            state["now"] -= 1
            return await super().is_open(ip, port)

    fake = Slow()
    hosts = [
        h(f"h{i}.example.com", rec(f"h{i}.example.com", f"203.0.113.{i}")) for i in range(1, 6)
    ]
    await scan(hosts, fake)
    assert MAX_CONCURRENCY == 4
    assert len(fake.calls) == 25
    assert state["max"] == 4


async def test_probe_error_counts_as_closed() -> None:
    class Boom(FakePortProbe):
        async def is_open(self, ip: str, port: int) -> bool:
            raise ProbeError("nope")

    assert await scan([h("a.example.com", rec("a.example.com", PUB))], Boom()) == []


async def test_skipped_when_probing_disabled() -> None:
    fake = FakePortProbe()
    with pytest.raises(SkipCheck):
        await scan([h("a.example.com", rec("a.example.com", PUB))], fake, probe=False)
    assert fake.calls == []
