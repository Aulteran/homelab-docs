"""Scan engine: check selection, probe construction and the async scan run."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from edgecheck import __version__
from edgecheck.baseline import Baseline
from edgecheck.checks import (
    BaseCheck,
    CheckContext,
    HostCheck,
    InventoryCheck,
    SkipCheck,
    all_checks,
)
from edgecheck.collectors.base import Collector, CollectorOutput
from edgecheck.config import ConfigError, EdgecheckConfig
from edgecheck.inventory import build_inventory
from edgecheck.ipranges import CloudflareRanges
from edgecheck.models import CheckResult, Finding, Host, ScanReport
from edgecheck.probes.base import Probes
from edgecheck.probes.cache import CachedProbes, Throttle
from edgecheck.probes.dns import DnspythonResolver
from edgecheck.probes.http import HttpxProbe, make_http_client
from edgecheck.probes.ports import TcpPortProbe
from edgecheck.probes.tls import SslTlsProbe
from edgecheck.redact import redact

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


def build_probes(cfg: EdgecheckConfig) -> Probes:
    """Real probe bundle (throttled, memoized). Close it with `close_probes` after the scan."""
    t = cfg.scan.timeout
    return CachedProbes(
        Probes(
            dns=DnspythonResolver.from_config(cfg.scan.resolvers, t),
            tls=SslTlsProbe(t),
            http=HttpxProbe(make_http_client(t), total_timeout=max(2 * t, 5.0)),
            ports=TcpPortProbe(),
        ),
        Throttle(cfg.scan.concurrency, cfg.scan.per_host),
    )


async def close_probes(probes: Probes) -> None:
    """Release network resources held by a probe bundle (the httpx client)."""
    inner = getattr(probes, "inner", probes)
    closer: Callable[[], Awaitable[None]] | None = getattr(inner.http, "aclose", None)
    if closer is not None:
        await closer()


def _split(values: Sequence[str] | None) -> list[str]:
    return [v.strip().upper() for raw in values or [] for v in raw.split(",") if v.strip()]


def select_checks(
    cfg: EdgecheckConfig,
    *,
    only: Sequence[str] | None = None,
    skip: Sequence[str] = (),
    ports: bool = False,
    probe: bool = True,
    npm: bool = False,
) -> list[BaseCheck]:
    """Pick the checks to run (sorted by id); unknown ids raise ConfigError.

    Order of precedence: config enabled/disabled, then --only/--skip, then capability gates:
    opt-in checks need ``ports``, NPM checks need the NPM source (``npm``), and probe checks
    are dropped when ``probe`` is False (except those with ``needs_probe = False``).
    """
    classes = all_checks()
    known = {c.id for c in classes}
    only_ids, skip_ids = _split(only), _split(skip)
    enabled = _split(cfg.checks.enabled)
    disabled = _split(cfg.checks.disabled)
    unknown = sorted(
        (set(only_ids) | set(skip_ids) | (set(enabled) - {"ALL"}) | set(disabled)) - known
    )
    if unknown:
        raise ConfigError(f"unknown check id(s): {', '.join(unknown)} (see `edgecheck checks`)")
    chosen: list[BaseCheck] = []
    for cls in classes:
        cid = cls.id
        if enabled and "ALL" not in enabled and cid not in enabled:
            continue
        if cid in disabled or cid in skip_ids:
            continue
        if only_ids and cid not in only_ids:
            continue
        if cls.opt_in and not ports:
            continue
        if cls.needs_npm and not npm:
            continue
        if cls.needs_probe and not probe:
            continue
        chosen.append(cls())
    return chosen


def _result(check: BaseCheck, host: str, findings: list[Finding]) -> CheckResult:
    return CheckResult(
        check_id=check.id,
        host=host,
        status="fail" if findings else "pass",
        findings=findings,
    )


async def _run_host_check(check: HostCheck, host: Host, ctx: CheckContext) -> CheckResult:
    try:
        return _result(check, host.name, list(await check.run(host, ctx)))
    except SkipCheck as skip:
        return CheckResult(
            check_id=check.id, host=host.name, status="skipped", detail=redact(skip.reason)
        )
    except Exception as exc:
        return CheckResult(
            check_id=check.id,
            host=host.name,
            status="error",
            detail=redact(f"{type(exc).__name__}: {exc}"),
        )


async def _run_inventory_check(check: InventoryCheck, ctx: CheckContext) -> CheckResult:
    try:
        return _result(check, "*", list(await check.run_inventory(ctx)))
    except SkipCheck as skip:
        return CheckResult(
            check_id=check.id, host="*", status="skipped", detail=redact(skip.reason)
        )
    except Exception as exc:
        return CheckResult(
            check_id=check.id,
            host="*",
            status="error",
            detail=redact(f"{type(exc).__name__}: {exc}"),
        )


async def _collect(collectors: Sequence[Collector]) -> list[CollectorOutput]:
    settled = await asyncio.gather(*(c.collect() for c in collectors), return_exceptions=True)
    outputs: list[CollectorOutput] = []
    for item in settled:
        if isinstance(item, BaseException):
            raise item  # CollectorError/ConfigError are mapped to exit 2 by the CLI
        outputs.append(item)
    return outputs


async def run_scan(
    cfg: EdgecheckConfig,
    *,
    collectors: Sequence[Collector],
    probes: Probes,
    cf: CloudflareRanges,
    checks: Sequence[BaseCheck],
    baseline: Baseline | None,
    now: datetime | None = None,
    probe_enabled: bool = True,
    config_path: str = "edgecheck.yaml",
) -> ScanReport:
    """Collect the inventory, run every check and apply the baseline."""
    started = now or datetime.now(UTC)
    outputs = await _collect(collectors)
    inventory_warnings: list[str] = []
    inventory = build_inventory(outputs, cfg, inventory_warnings)
    ctx = CheckContext(
        config=cfg,
        probes=probes,
        cf=cf,
        now=now or started,
        probe_enabled=probe_enabled,
        inventory=inventory,
    )
    coros: list[Awaitable[CheckResult]] = []
    for check in sorted(checks, key=lambda c: c.id):
        if isinstance(check, InventoryCheck):
            coros.append(_run_inventory_check(check, ctx))
        elif isinstance(check, HostCheck):
            for host in inventory.sorted_hosts():
                if check.needs_probe and not host.probeable:
                    continue
                if check.needs_npm and not host.proxy_hosts:
                    continue
                coros.append(_run_host_check(check, host, ctx))
    results = list(await asyncio.gather(*coros))

    warnings = [redact(w) for out in outputs for w in out.warnings] + inventory_warnings
    if baseline is not None:
        flat = [f for r in results for f in r.findings]
        applied, base_warnings = baseline.apply(flat, ctx.now)
        it = iter(applied)
        results = [
            r.model_copy(update={"findings": [next(it) for _ in r.findings]}) for r in results
        ]
        warnings.extend(redact(w) for w in base_warnings)

    return ScanReport(
        tool_version=__version__,
        started_at=started,
        finished_at=now or datetime.now(UTC),
        config_path=config_path,
        hosts=[h.name for h in inventory.sorted_hosts()],
        checks_run=sorted(c.id for c in checks),
        results=results,
        warnings=list(dict.fromkeys(warnings)),
    )
