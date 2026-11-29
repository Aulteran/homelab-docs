"""Reporter registry and terminal renderer tests."""

from __future__ import annotations

import sys
import types
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import ClassVar

import pytest
from rich.console import Console
from typer.testing import CliRunner

from edgecheck import cli
from edgecheck.models import CheckResult, Finding, ScanReport, Severity
from edgecheck.reporters import FORMATS, get_reporter, render_terminal
from edgecheck.reporters import base as reporters_base
from tests.conftest import make_fake_probes


class StubReporter:
    format: ClassVar[str] = "json"

    def render(self, report: ScanReport) -> str:
        return f"stub:{len(report.hosts)}"


def make_report(**kw: object) -> ScanReport:
    now = datetime(2026, 1, 15, tzinfo=UTC)
    base: dict[str, object] = {
        "tool_version": "0.0.0-test",
        "started_at": now,
        "finished_at": now,
        "config_path": "c.yaml",
        "hosts": ["a.example.com", "b.example.com"],
        "checks_run": ["X"],
        "results": [],
    }
    base.update(kw)
    return ScanReport.model_validate(base)


def test_formats_constant() -> None:
    assert FORMATS == ("table", "json", "markdown", "html", "sarif")


def test_unknown_format_raises() -> None:
    with pytest.raises(ValueError, match="unknown format"):
        get_reporter("table")


def test_missing_module_is_not_implemented(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(reporters_base.REPORTER_MODULES, "json", "edgecheck.reporters.absent")
    with pytest.raises(NotImplementedError, match="not implemented yet"):
        get_reporter("json")


def test_broken_import_inside_module_is_not_swallowed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "edgecheck_broken_reporter.py").write_text(
        "import edgecheck_missing_dependency\n", encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(reporters_base.REPORTER_MODULES, "json", "edgecheck_broken_reporter")
    with pytest.raises(ModuleNotFoundError, match="edgecheck_missing_dependency"):
        get_reporter("json")


def test_registered_module_is_used_by_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    mod = types.ModuleType("edgecheck_stub_reporter")
    mod.REPORTER = StubReporter()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "edgecheck_stub_reporter", mod)
    monkeypatch.setitem(reporters_base.REPORTER_MODULES, "json", "edgecheck_stub_reporter")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "build_probes", lambda cfg: make_fake_probes())
    cfg = tmp_path / "e.yaml"
    cfg.write_text(
        "domains: [example.com]\nsources: {cloudflare: {enabled: false}}\n", encoding="utf-8"
    )
    runner = CliRunner()
    res = runner.invoke(cli.app, ["scan", "-c", str(cfg), "-f", "json"])
    assert res.exit_code == 0
    assert res.output == "stub:0\n"
    out = tmp_path / "r.json"
    res = runner.invoke(cli.app, ["scan", "-c", str(cfg), "-f", "json", "-o", str(out)])
    assert res.exit_code == 0
    assert out.read_text(encoding="utf-8") == "stub:0"


def render(report: ScanReport) -> str:
    buf = StringIO()
    render_terminal(report, Console(file=buf, width=100, color_system=None, highlight=False))
    return buf.getvalue()


def test_terminal_groups_by_host_and_escapes_markup() -> None:
    def f(host: str, sev: Severity, msg: str) -> Finding:
        return Finding(check_id="C", host=host, severity=sev, title="t", message=msg, key=msg)

    results = [
        CheckResult(
            check_id="C",
            host="b.example.com",
            status="fail",
            findings=[
                f("b.example.com", Severity.LOW, "low [red]thing[/red]"),
                f("b.example.com", Severity.CRITICAL, "crit"),
            ],
        ),
        CheckResult(
            check_id="C",
            host="a.example.com",
            status="fail",
            findings=[f("a.example.com", Severity.INFO, "info")],
        ),
        CheckResult(check_id="D", host="a.example.com", status="skipped", detail="why"),
    ]
    text = render(make_report(results=results, warnings=["careful [x]"]))
    assert text.index("a.example.com") < text.index("b.example.com")
    assert text.index("CRITICAL") < text.index("LOW")
    assert "low [red]thing[/red]" in text
    assert "warning: careful [x]" in text
    assert "critical: 1" in text
    assert "Skipped: 1" in text
    assert "(2 with findings)" in text
