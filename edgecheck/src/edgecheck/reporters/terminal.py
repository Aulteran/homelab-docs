"""Rich terminal ("table") report."""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from edgecheck.models import ScanReport, Severity

SEVERITY_STYLES: dict[Severity, str] = {
    Severity.CRITICAL: "bold red",
    Severity.HIGH: "red",
    Severity.MEDIUM: "yellow",
    Severity.LOW: "cyan",
    Severity.INFO: "dim",
}


def render_terminal(report: ScanReport, console: Console) -> None:
    """Print one table per host with active findings, then a summary panel."""
    active = report.active_findings()
    by_host: dict[str, list[int]] = {}
    for idx, finding in enumerate(active):
        by_host.setdefault(finding.host, []).append(idx)

    for host in sorted(by_host):
        table = Table(
            title=escape(host), title_justify="left", box=box.SIMPLE_HEAD, show_lines=False
        )
        table.add_column("Severity")
        table.add_column("Check")
        table.add_column("Finding", overflow="fold")
        for idx in by_host[host]:
            f = active[idx]
            style = SEVERITY_STYLES[f.severity]
            table.add_row(
                Text(f.severity.value.upper(), style=style),
                f.check_id,
                Text(f.message),
            )
        console.print(table)

    if not active:
        console.print("[green]No active findings.[/green]")
    console.print(_summary(report, len(by_host)))


def _summary(report: ScanReport, hosts_with_findings: int) -> Panel:
    counts = report.counts()
    sev_line = Text()
    for sev in reversed(list(Severity)):
        if sev_line:
            sev_line.append("  ")
        sev_line.append(f"{sev.value}: {counts[sev]}", style=SEVERITY_STYLES[sev])

    errors = [r for r in report.results if r.status == "error"]
    skipped = [r for r in report.results if r.status == "skipped"]

    lines = Text()
    lines.append_text(sev_line)
    lines.append(f"\nHosts scanned: {len(report.hosts)} ({hosts_with_findings} with findings)")
    lines.append(f"\nChecks run: {len(report.checks_run)}")
    lines.append(f"\nSuppressed by baseline: {len(report.suppressed_findings())}")
    lines.append(f"\nErrors: {len(errors)}   Skipped: {len(skipped)}")
    for r in errors:
        lines.append(f"\n  error {r.check_id} on {r.host}: {r.detail}", style="red")
    for w in report.warnings:
        lines.append(f"\n  warning: {w}", style="yellow")
    return Panel(lines, title="edgecheck summary", title_align="left", expand=False)
