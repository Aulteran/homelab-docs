from datetime import UTC, datetime

import pytest

from edgecheck.models import (
    CheckResult,
    DnsRecord,
    Finding,
    Host,
    Inventory,
    ScanReport,
    Severity,
)

NOW = datetime(2026, 1, 15, tzinfo=UTC)


def finding(
    check: str = "X", host: str = "a.example.com", sev: Severity = Severity.LOW, key: str = ""
) -> Finding:
    return Finding(check_id=check, host=host, severity=sev, title="t", message="m", key=key)


def report(*findings: Finding) -> ScanReport:
    return ScanReport(
        tool_version="0",
        started_at=NOW,
        finished_at=NOW,
        config_path="c.yaml",
        hosts=[],
        checks_run=[],
        results=[CheckResult(check_id="X", host="*", status="fail", findings=list(findings))],
    )


def test_severity_ordering_and_parse() -> None:
    ranks = [s.rank for s in Severity]
    assert ranks == [0, 1, 2, 3, 4]
    assert Severity.parse(" HIGH ") is Severity.HIGH
    with pytest.raises(ValueError, match="unknown severity"):
        Severity.parse("bogus")


def test_fingerprint_stable_and_discriminating() -> None:
    a = finding(key="1.2.3.4")
    assert a.fingerprint == finding(key="1.2.3.4", sev=Severity.HIGH).fingerprint
    assert len(a.fingerprint) == 16
    assert a.fingerprint != finding(key="1.2.3.5").fingerprint
    assert "fingerprint" in a.model_dump()


def test_host_properties() -> None:
    assert Host(name="*.example.com").is_wildcard
    assert not Host(name="*.example.com").probeable
    assert not Host(name="_dmarc.example.com").probeable
    assert Host(name="www.example.com").probeable
    rec = DnsRecord(name="a", type="A", content="192.0.2.1", proxied=True, source="cloudflare")
    assert Host(name="a", records=[rec]).proxied
    assert Host(name="a", expect_proxied=True).proxied
    assert not Host(name="a").proxied


def test_inventory_sorted() -> None:
    inv = Inventory(hosts={"b": Host(name="b"), "a": Host(name="a")})
    assert [h.name for h in inv.sorted_hosts()] == ["a", "b"]


def test_report_sorting_counts_and_exit_code() -> None:
    low = finding("A", "z.example.com", Severity.LOW)
    high = finding("B", "a.example.com", Severity.HIGH)
    med = finding("C", "a.example.com", Severity.MEDIUM)
    sup = high.model_copy(update={"baselined": True, "host": "q.example.com"})
    r = report(low, med, high, sup)
    assert [f.check_id for f in r.active_findings()] == ["B", "C", "A"]
    assert len(r.suppressed_findings()) == 1
    assert r.counts()[Severity.HIGH] == 1
    assert r.max_severity() is Severity.HIGH
    assert r.exit_code(Severity.HIGH) == 1
    assert r.exit_code("never") == 0
    assert report(low).exit_code(Severity.MEDIUM) == 0
    assert report().max_severity() is None
