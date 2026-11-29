from __future__ import annotations

from edgecheck.collectors.base import CollectorOutput
from edgecheck.inventory import build_inventory
from edgecheck.models import DnsRecord, ProxyHost
from tests.conftest import make_config


def rec(name: str, content: str = "203.0.113.1", rtype: str = "A", **kw: object) -> DnsRecord:
    return DnsRecord(name=name, type=rtype, content=content, source="cloudflare", **kw)  # type: ignore[arg-type]


def ph(pid: int, *names: str) -> ProxyHost:
    return ProxyHost(
        id=pid,
        domain_names=list(names),
        forward_scheme="http",
        forward_host="192.0.2.1",
        forward_port=80,
    )


def test_merge_and_attach_proxy_hosts() -> None:
    out1 = CollectorOutput(
        records=[
            rec("a.example.com", proxied=True, zone="example.com"),
            rec("a.example.com", proxied=True, zone="example.com"),  # duplicate
            rec("b.example.com", "198.51.100.2"),
        ]
    )
    out2 = CollectorOutput(proxy_hosts=[ph(1, "A.example.com", "b.example.com", "c.example.com")])
    inv = build_inventory([out1, out2], make_config())
    assert list(inv.hosts) == ["a.example.com", "b.example.com", "c.example.com"]
    a = inv.hosts["a.example.com"]
    assert len(a.records) == 1 and a.zone == "example.com" and a.sources == {"cloudflare", "npm"}
    assert [p.id for p in inv.hosts["b.example.com"].proxy_hosts] == [1]
    assert inv.hosts["c.example.com"].sources == {"npm"}
    assert [h.name for h in inv.sorted_hosts()] == list(inv.hosts)


def test_domain_boundary() -> None:
    out = CollectorOutput(
        records=[
            rec("evil-example.com"),
            rec("example.com.evil.net"),
            rec("example.net"),
            rec("example.com"),
            rec("x.sub.example.com"),
        ],
        proxy_hosts=[ph(1, "other.org", "ok.example.com")],
    )
    inv = build_inventory([out], make_config())
    assert set(inv.hosts) == {"example.com", "x.sub.example.com", "ok.example.com"}
    assert inv.hosts["ok.example.com"].proxy_hosts[0].domain_names == [
        "other.org",
        "ok.example.com",
    ]


def test_globs_case_insensitive() -> None:
    cfg = make_config(
        include=["*.Example.com"], exclude=["_*", "*.LAN.example.com", "skip.example.com"]
    )
    out = CollectorOutput(
        records=[
            rec("example.com"),  # not matched by include
            rec("a.example.com"),
            rec("_dmarc.example.com", rtype="CNAME", content="x.example.net"),
            rec("h.lan.example.com"),
            rec("Skip.example.com"),
            rec("*.example.com"),
        ]
    )
    inv = build_inventory([out], cfg)
    assert set(inv.hosts) == {"a.example.com", "*.example.com"}
    assert inv.hosts["*.example.com"].is_wildcard


def test_record_types_filtered() -> None:
    out = CollectorOutput(records=[rec("a.example.com", "v=x", "TXT"), rec("a.example.com")])
    inv = build_inventory([out], make_config())
    assert [r.type for r in inv.hosts["a.example.com"].records] == ["A"]


def test_static_hosts_expect_proxied_and_boundary() -> None:
    cfg = make_config(
        sources={
            "static": {
                "hosts": [
                    {"name": "app.example.com", "expect_proxied": True},
                    {"name": "plain.example.com"},
                    {"name": "outside.example.org", "expect_proxied": True},
                ]
            }
        }
    )
    static_rec = DnsRecord(name="app.example.com", type="A", content="192.0.2.9", source="static")
    inv = build_inventory([CollectorOutput(records=[static_rec])], cfg)
    assert set(inv.hosts) == {"app.example.com", "plain.example.com"}
    app = inv.hosts["app.example.com"]
    assert app.expect_proxied is True and app.proxied and app.sources == {"static"}
    assert inv.hosts["plain.example.com"].expect_proxied is None


def test_empty() -> None:
    assert build_inventory([], make_config()).hosts == {}


def test_invalid_name_seen_twice_is_counted_once() -> None:
    bad = "evil.com/.example.com"
    out = CollectorOutput(records=[rec(bad), rec(bad, "198.51.100.9")], proxy_hosts=[ph(2, bad)])
    warnings: list[str] = []
    inv = build_inventory([out], make_config(), warnings=warnings)
    assert inv.hosts == {}
    assert warnings == ["skipped 1 name(s) that are not valid DNS hostnames"]
