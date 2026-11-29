"""Command-line interface for edgecheck.

Exit codes: 0 clean, 1 active finding at or above ``--fail-on``, 2 config/usage/collector error.
Machine output goes to stdout (or ``-o``); progress and warnings go to stderr.
"""

from __future__ import annotations

import asyncio
import errno
import io
import os
from pathlib import Path
from typing import Annotated, Literal, NoReturn

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from edgecheck import __version__
from edgecheck.baseline import Baseline
from edgecheck.checks import all_checks
from edgecheck.collectors import CollectorError, build_collectors, make_api_client
from edgecheck.config import STARTER_CONFIG, ConfigError, EdgecheckConfig, load_config
from edgecheck.engine import build_probes, close_probes, run_scan, select_checks
from edgecheck.ipranges import CloudflareRanges
from edgecheck.models import FailOn, ScanReport, Severity, mask_report_ips
from edgecheck.redact import redact
from edgecheck.reporters import FORMATS, get_reporter, render_terminal

app = typer.Typer(
    name="edgecheck",
    help="Audit the public edge of domains you own.",
    no_args_is_help=True,
    add_completion=False,
    # Rich tracebacks print local variables, which would include API tokens and passwords.
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
)

EXIT_USAGE = 2
ConfigOpt = Annotated[Path, typer.Option("--config", "-c", help="Path to edgecheck.yaml.")]


def _err() -> Console:
    return Console(stderr=True, highlight=False)


def _die(message: str) -> NoReturn:
    _err().print(f"[red]error:[/red] {escape(redact(message))}")
    raise typer.Exit(EXIT_USAGE)


def _parse_fail_on(value: str) -> FailOn:
    if value.strip().lower() == "never":
        return "never"
    try:
        return Severity.parse(value)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None


def _csv(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [p.strip() for p in value.split(",") if p.strip()]


def _baseline_path(cfg: EdgecheckConfig, config_path: Path) -> Path:
    p = Path(cfg.baseline).expanduser()
    return p if p.is_absolute() else config_path.parent / p


async def _scan_async(
    cfg: EdgecheckConfig,
    *,
    config_path: Path,
    only: list[str] | None,
    skip: list[str] | None,
    ports: bool,
    probe: bool,
    refresh_cf: bool,
    baseline: Baseline | None,
) -> ScanReport:
    checks = select_checks(
        cfg,
        only=only,
        skip=skip or [],
        ports=ports,
        probe=probe,
        npm=cfg.sources.npm.enabled,
    )
    client = make_api_client(cfg)
    probes = build_probes(cfg)
    try:
        cf_warning: str | None = None
        if refresh_cf:
            cf, cf_warning = await CloudflareRanges.fetch_or_bundled(client)
        else:
            cf = CloudflareRanges.bundled()
        report = await run_scan(
            cfg,
            collectors=build_collectors(cfg, client),
            probes=probes,
            cf=cf,
            checks=checks,
            baseline=baseline,
            probe_enabled=probe,
            config_path=str(config_path),
        )
        if cf_warning:
            report.warnings.insert(0, redact(cf_warning))
        return report
    finally:
        await client.aclose()
        await close_probes(probes)


def _execute(
    config_path: Path,
    *,
    only: list[str] | None = None,
    skip: list[str] | None = None,
    ports: bool = False,
    probe: bool = True,
    refresh_cf: bool = False,
    baseline_path: Path | Literal["config"] | None = "config",
    concurrency: int | None = None,
    timeout: float | None = None,
    verbose: bool = False,
    redact_ips: bool = False,
) -> tuple[EdgecheckConfig, ScanReport]:
    """Load config, run the scan; every expected failure becomes exit code 2."""
    try:
        cfg = load_config(config_path)
        overrides: dict[str, object] = {}
        if concurrency is not None:
            overrides["concurrency"] = concurrency
        if timeout is not None:
            overrides["timeout"] = timeout
        if overrides:
            cfg = cfg.model_copy(update={"scan": cfg.scan.model_copy(update=overrides)})
        baseline: Baseline | None = None
        if baseline_path == "config":
            baseline = Baseline.load(_baseline_path(cfg, config_path))
        elif baseline_path is not None:
            baseline = Baseline.load(baseline_path)
        report = asyncio.run(
            _scan_async(
                cfg,
                config_path=config_path,
                only=only,
                skip=skip,
                ports=ports,
                probe=probe,
                refresh_cf=refresh_cf,
                baseline=baseline,
            )
        )
    except (ConfigError, CollectorError) as exc:
        _die(str(exc))
    except Exception as exc:
        # Never let a traceback (and the locals/messages in it) leak credentials.
        _die(f"unexpected {type(exc).__name__} during scan (details withheld to protect secrets)")
    if redact_ips:
        report = mask_report_ips(report)
    if verbose:
        err = _err()
        err.print(
            f"scanned {len(report.hosts)} host(s) with {len(report.checks_run)} check(s): "
            + escape(", ".join(report.checks_run))
        )
        for w in report.warnings:
            err.print(f"[yellow]warning:[/yellow] {escape(w)}")
    return cfg, report


@app.callback()
def main() -> None:
    """Audit the public edge of domains you own."""


@app.command()
def version() -> None:
    """Print the edgecheck version."""
    typer.echo(f"edgecheck {__version__}")


@app.command()
def scan(
    config: ConfigOpt = Path("edgecheck.yaml"),
    format_: Annotated[
        str, typer.Option("--format", "-f", help=f"Output format: {'|'.join(FORMATS)}.")
    ] = "table",
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write the report to FILE.")
    ] = None,
    fail_on: Annotated[
        str | None, typer.Option(help="Exit 1 at/above this severity, or 'never'.")
    ] = None,
    only: Annotated[str | None, typer.Option(help="Comma-separated check ids to run.")] = None,
    skip: Annotated[str | None, typer.Option(help="Comma-separated check ids to skip.")] = None,
    ports: Annotated[bool, typer.Option("--ports", help="Also run the opt-in port check.")] = False,
    no_probe: Annotated[
        bool, typer.Option("--no-probe", help="Do not touch hosts; use collected data only.")
    ] = False,
    refresh_cf_ranges: Annotated[
        bool, typer.Option("--refresh-cf-ranges", help="Fetch current Cloudflare IP ranges.")
    ] = False,
    baseline: Annotated[
        Path | None, typer.Option(help="Baseline file (default: from config).")
    ] = None,
    no_baseline: Annotated[
        bool, typer.Option("--no-baseline", help="Ignore the baseline.")
    ] = False,
    concurrency: Annotated[
        int | None, typer.Option(min=1, max=64, help="Override scan.concurrency.")
    ] = None,
    timeout: Annotated[
        float | None, typer.Option(min=0.1, max=60, help="Override scan.timeout.")
    ] = None,
    redact_ips: Annotated[
        bool,
        typer.Option(
            "--redact-ips",
            help="Replace every IP address in the output with a placeholder such as [ip-1].",
        ),
    ] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Log to stderr.")] = False,
) -> None:
    """Scan the domains in the config and report findings."""
    fmt = format_.strip().lower()
    if fmt not in FORMATS:
        raise typer.BadParameter(f"expected one of: {', '.join(FORMATS)}", param_hint="--format")
    threshold = _parse_fail_on(fail_on) if fail_on is not None else None
    if baseline is not None and no_baseline:
        raise typer.BadParameter("--baseline and --no-baseline are mutually exclusive")
    reporter = None
    if fmt != "table":
        try:
            reporter = get_reporter(fmt)
        except NotImplementedError as exc:
            _die(str(exc))

    cfg, report = _execute(
        config,
        only=_csv(only),
        skip=_csv(skip),
        ports=ports,
        probe=not no_probe,
        refresh_cf=refresh_cf_ranges,
        baseline_path=None if no_baseline else (baseline if baseline is not None else "config"),
        concurrency=concurrency,
        timeout=timeout,
        verbose=verbose,
        redact_ips=redact_ips,
    )

    if reporter is not None:
        text = reporter.render(report)
        if output is None:
            typer.echo(text, nl=not text.endswith("\n"))
        else:
            _write_output(output, text)
    elif output is None:
        render_terminal(report, Console(highlight=False))
    else:
        buffer = io.StringIO()
        render_terminal(report, Console(file=buffer, width=100, color_system=None, highlight=False))
        _write_output(output, buffer.getvalue())

    raise typer.Exit(report.exit_code(threshold if threshold is not None else cfg.fail_on))


def _write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` without ever following a symlink at the final component."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_TRUNC
    try:
        fd = os.open(path, flags, 0o666)
    except OSError as exc:
        if exc.errno == errno.ELOOP or path.is_symlink():
            _die(f"refusing to write through a symlink: {path}")
        _die(f"cannot write {path}: {exc.strerror}")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def _write_output(path: Path, text: str) -> None:
    _write_text(path, text)


@app.command()
def init(
    path: Annotated[Path, typer.Option(help="Where to write the starter config.")] = Path(
        "edgecheck.yaml"
    ),
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing file.")] = False,
) -> None:
    """Write a starter edgecheck.yaml."""
    if path.exists() and not force:
        _die(f"{path} already exists (use --force to overwrite)")
    _write_text(path, STARTER_CONFIG)
    typer.echo(f"Wrote {path}. Edit `domains`, then run: edgecheck scan -c {path}")


@app.command()
def checks(
    format_: Annotated[str, typer.Option("--format", "-f", help="table or markdown.")] = "table",
) -> None:
    """List every check (markdown output is the docs/checks.md source)."""
    fmt = format_.strip().lower()
    if fmt == "markdown":
        typer.echo(_checks_markdown(), nl=False)
    elif fmt == "table":
        table = Table(box=None, pad_edge=False)
        for col in ("ID", "Severity", "Needs", "Title"):
            table.add_column(col)
        for cls in all_checks():
            table.add_row(cls.id, cls.severity.value, ", ".join(_flags(cls)) or "-", cls.title)
        Console(highlight=False).print(table)
    else:
        raise typer.BadParameter("expected table or markdown", param_hint="--format")


def _flags(cls: type) -> list[str]:
    out = []
    if getattr(cls, "needs_probe", False):
        out.append("probe")
    if getattr(cls, "needs_npm", False):
        out.append("npm")
    if getattr(cls, "opt_in", False):
        out.append("--ports")
    return out


def _checks_markdown() -> str:
    lines = [
        "# Checks",
        "",
        "Generated by `edgecheck checks --format markdown`. Do not edit by hand.",
        "",
        "| ID | Default severity | Needs | Title |",
        "|---|---|---|---|",
    ]
    for cls in all_checks():
        needs = ", ".join(_flags(cls)) or "-"
        lines.append(
            f"| [`{cls.id}`](#{cls.id.lower()}) | {cls.severity.value} | {needs} | {cls.title} |"
        )
    for cls in all_checks():
        lines += [
            "",
            f"## {cls.id}",
            "",
            f"**{cls.title}** (default severity: {cls.severity.value})",
            "",
        ]
        flags = _flags(cls)
        if flags:
            lines += [f"Requires: {', '.join(flags)}.", ""]
        lines += [f"**Why it matters.** {cls.rationale}", "", f"**Fix.** {cls.remediation}"]
    return "\n".join(lines) + "\n"


@app.command()
def baseline(
    config: ConfigOpt = Path("edgecheck.yaml"),
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Baseline file (default: from config).")
    ] = None,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace the file instead of merging.")
    ] = False,
    no_probe: Annotated[bool, typer.Option("--no-probe", help="Do not touch hosts.")] = False,
) -> None:
    """Accept all current findings into the baseline file (reasons start with TODO)."""
    cfg, report = _execute(config, probe=not no_probe, baseline_path=None)
    path = output if output is not None else _baseline_path(cfg, config)
    try:
        current = Baseline() if overwrite else Baseline.load(path)
        added = current.merge_from(report.active_findings())
    except ConfigError as exc:
        _die(str(exc))
    _write_text(path, current.dump())
    typer.echo(
        f"Wrote {path}: {added} new entr{'y' if added == 1 else 'ies'}. "
        "Replace each TODO reason before committing."
    )
