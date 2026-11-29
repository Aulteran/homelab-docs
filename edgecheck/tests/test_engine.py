"""Engine tests: check selection and run_scan orchestration (offline, fakes only)."""

from __future__ import annotations

from datetime import date
from typing import ClassVar

import pytest

from edgecheck.baseline import Baseline, BaselineEntry
from edgecheck.checks import HostCheck, InventoryCheck, SkipCheck
from edgecheck.checks.dns import OriginExposed
from edgecheck.collectors.base import CollectorError, CollectorOutput
from edgecheck.config import ConfigError
from edgecheck.engine import build_probes, close_probes, run_scan, select_checks
from edgecheck.ipranges import CloudflareRanges
from edgecheck.models import DnsRecord, Finding, Host, Severity
from edgecheck.probes.cache import CachedProbes
from edgecheck.probes.http import HttpxProbe
from edgecheck.redact import clear_secrets, register_secret
from tests.conftest import FIXED_NOW, make_config, make_fake_probes

ORIGIN = "203.0.113.10"


class FakeCollector:
    name = "fake"

    def __init__(self, output: CollectorOutput | None = None, error: Exception | None = None):
        self.output = output or CollectorOutput()
        self.error = error

    async def collect(self) -> CollectorOutput:
        if self.error:
            raise self.error
        return self.output


def rec(name: str, ip: str = ORIGIN, proxied: bool | None = False) -> DnsRecord:
    return DnsRecord(name=name, type="A", content=ip, proxied=proxied, source="cloudflare")


class Boom(HostCheck):
    id: ClassVar[str] = "BOOM"
    title: ClassVar[str] = "boom"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = "r"
    remediation: ClassVar[str] = "f"
    seen: ClassVar[list[str]] = []

    async def run(self, host: Host, ctx: object) -> list[Finding]:
        raise RuntimeError("kaput secret-value-123")


class Skipper(HostCheck):
    id: ClassVar[str] = "SKIPPER"
    title: ClassVar[str] = "s"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = "r"
    remediation: ClassVar[str] = "f"

    async def run(self, host: Host, ctx: object) -> list[Finding]:
        raise SkipCheck("nothing to do")


class Probing(HostCheck):
    id: ClassVar[str] = "PROBING"
    title: ClassVar[str] = "p"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = "r"
    remediation: ClassVar[str] = "f"
    needs_probe: ClassVar[bool] = True
    seen: ClassVar[list[str]] = []

    async def run(self, host: Host, ctx: object) -> list[Finding]:
        Probing.seen.append(host.name)
        return []


class Inv(InventoryCheck):
    id: ClassVar[str] = "INV"
    title: ClassVar[str] = "i"
    severity: ClassVar[Severity] = Severity.INFO
    rationale: ClassVar[str] = "r"
    remediation: ClassVar[str] = "f"

    async def run_inventory(self, ctx: object) -> list[Finding]:
        return [self.finding("app.example.com", "inventory finding", key="k")]


class InvBoom(InventoryCheck):
    id: ClassVar[str] = "INV_BOOM"
    title: ClassVar[str] = "i"
    severity: ClassVar[Severity] = Severity.INFO
    rationale: ClassVar[str] = "r"
    remediation: ClassVar[str] = "f"

    async def run_inventory(self, ctx: object) -> list[Finding]:
        raise SkipCheck("probing disabled")


def ids(checks: list) -> list[str]:  # type: ignore[type-arg]
    return [c.id for c in checks]


# ---- select_checks -------------------------------------------------------------------


def test_default_selection_excludes_opt_in_and_npm() -> None:
    got = ids(select_checks(make_config()))
    assert "RISKY_PORT_OPEN" not in got
    assert not any(i.startswith("NPM_") for i in got)
    assert {"ORIGIN_EXPOSED", "TLS_EXPIRY", "SECURITY_HEADERS"} <= set(got)
    assert got == sorted(got)


def test_ports_and_npm_enable_gated_checks() -> None:
    got = ids(select_checks(make_config(), ports=True, npm=True))
    assert "RISKY_PORT_OPEN" in got
    assert "NPM_NO_HSTS" in got


def test_no_probe_keeps_non_probe_checks() -> None:
    got = ids(select_checks(make_config(), probe=False, npm=True, ports=True))
    assert "ORIGIN_EXPOSED" in got
    assert "PRIVATE_IP_PUBLISHED" in got
    assert "NPM_ADMIN_EXPOSED" in got
    assert "TLS_EXPIRY" not in got
    assert "RISKY_PORT_OPEN" not in got


def test_only_and_skip() -> None:
    cfg = make_config()
    assert ids(select_checks(cfg, only=["origin_exposed,TLS_EXPIRY"])) == [
        "ORIGIN_EXPOSED",
        "TLS_EXPIRY",
    ]
    got = ids(select_checks(cfg, skip=["TLS_EXPIRY"]))
    assert "TLS_EXPIRY" not in got
    assert "TLS_INVALID" in got


def test_config_enabled_disabled() -> None:
    cfg = make_config(
        checks={"enabled": ["ORIGIN_EXPOSED", "TLS_EXPIRY"], "disabled": ["TLS_EXPIRY"]}
    )
    assert ids(select_checks(cfg)) == ["ORIGIN_EXPOSED"]


def test_unknown_ids_raise() -> None:
    with pytest.raises(ConfigError, match="NOPE"):
        select_checks(make_config(), only=["NOPE"])
    with pytest.raises(ConfigError, match="BAD"):
        select_checks(make_config(checks={"disabled": ["BAD"]}))


# ---- run_scan ------------------------------------------------------------------------


async def scan(
    records: list[DnsRecord],
    checks: list,  # type: ignore[type-arg]
    *,
    baseline: Baseline | None = None,
    collectors: list | None = None,  # type: ignore[type-arg]
    probe_enabled: bool = True,
):  # type: ignore[no-untyped-def]
    return await run_scan(
        make_config(),
        collectors=collectors
        if collectors is not None
        else [FakeCollector(CollectorOutput(records=records))],
        probes=make_fake_probes(),
        cf=CloudflareRanges.bundled(),
        checks=checks,
        baseline=baseline,
        now=FIXED_NOW,
        probe_enabled=probe_enabled,
        config_path="cfg.yaml",
    )


async def test_scan_reports_findings_and_metadata() -> None:
    report = await scan([rec("app.example.com")], [OriginExposed()])
    assert report.hosts == ["app.example.com"]
    assert report.checks_run == ["ORIGIN_EXPOSED"]
    assert report.config_path == "cfg.yaml"
    assert report.started_at == report.finished_at == FIXED_NOW
    (res,) = report.results
    assert res.status == "fail"
    assert res.findings[0].key == ORIGIN
    assert report.exit_code(Severity.MEDIUM) == 1


async def test_clean_host_passes() -> None:
    report = await scan([rec("app.example.com", "104.16.0.1", proxied=True)], [OriginExposed()])
    assert [r.status for r in report.results] == ["pass"]
    assert report.exit_code(Severity.INFO) == 0


async def test_raising_check_becomes_error_and_scan_continues() -> None:
    clear_secrets()
    register_secret("secret-value-123")
    try:
        report = await scan([rec("app.example.com")], [Boom(), OriginExposed()])
    finally:
        clear_secrets()
    by_id = {r.check_id: r for r in report.results}
    assert by_id["BOOM"].status == "error"
    assert by_id["BOOM"].detail is not None
    assert "RuntimeError" in by_id["BOOM"].detail
    assert "secret-value-123" not in by_id["BOOM"].detail
    assert by_id["ORIGIN_EXPOSED"].status == "fail"


async def test_skip_check_and_inventory_check_results() -> None:
    report = await scan([rec("app.example.com")], [Skipper(), Inv(), InvBoom()])
    by_id = {r.check_id: r for r in report.results}
    assert by_id["SKIPPER"].status == "skipped"
    assert by_id["SKIPPER"].detail == "nothing to do"
    assert by_id["INV"].host == "*"
    assert by_id["INV"].status == "fail"
    assert by_id["INV_BOOM"].status == "skipped"
    assert by_id["INV_BOOM"].host == "*"


async def test_probe_checks_only_run_on_probeable_hosts() -> None:
    Probing.seen.clear()
    records = [rec("app.example.com"), rec("*.example.com"), rec("_dmarc.example.com")]
    await scan(records, [Probing()])
    assert Probing.seen == ["app.example.com"]


async def test_baseline_suppresses_and_warns() -> None:
    bl = Baseline(
        accepted=[
            BaselineEntry(check="ORIGIN_EXPOSED", host="app.*", key=ORIGIN, reason="TODO: why"),
            BaselineEntry(check="OLD", host="*", reason="gone", expires=date(2025, 1, 1)),
        ]
    )
    report = await scan([rec("app.example.com")], [OriginExposed()], baseline=bl)
    assert report.active_findings() == []
    (sup,) = report.suppressed_findings()
    assert sup.baseline_reason == "TODO: why"
    assert any("TODO reason" in w for w in report.warnings)
    assert any("expired" in w for w in report.warnings)
    assert report.exit_code(Severity.INFO) == 0


async def test_collector_warnings_are_collected_and_deduped() -> None:
    out = CollectorOutput(warnings=["w1", "w1"])
    report = await scan([], [], collectors=[FakeCollector(out), FakeCollector(out)])
    assert report.warnings == ["w1"]


async def test_collector_error_propagates() -> None:
    with pytest.raises(CollectorError, match="denied"):
        await scan(
            [], [OriginExposed()], collectors=[FakeCollector(error=CollectorError("denied"))]
        )


async def test_default_now_uses_clock() -> None:
    report = await run_scan(
        make_config(),
        collectors=[],
        probes=make_fake_probes(),
        cf=CloudflareRanges.bundled(),
        checks=[],
        baseline=None,
    )
    assert report.started_at <= report.finished_at
    assert report.hosts == []


# ---- probes --------------------------------------------------------------------------


async def test_build_probes_and_close() -> None:
    probes = build_probes(make_config())
    assert isinstance(probes, CachedProbes)
    inner_http = probes.inner.http
    assert isinstance(inner_http, HttpxProbe)
    await close_probes(probes)
    assert inner_http._client.is_closed


async def test_close_probes_tolerates_fakes() -> None:
    await close_probes(make_fake_probes())
