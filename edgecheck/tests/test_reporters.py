"""Reporter tests: golden files (md/json/sarif), SARIF structure, HTML and Markdown safety.

Regenerate goldens intentionally with ``UPDATE_GOLDEN=1 pytest tests/test_reporters.py``.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from importlib import resources
from pathlib import Path

import pytest
from typer.testing import CliRunner

from edgecheck import cli
from edgecheck.models import CheckResult, Finding, ScanReport, Severity
from edgecheck.reporters import get_reporter
from edgecheck.reporters.markdown import md_escape
from edgecheck.reporters.sarif import SECURITY_SEVERITY
from tests.conftest import make_fake_probes

GOLDEN = Path(__file__).parent / "golden"
NOW = datetime(2026, 1, 15, tzinfo=UTC)
HOSTILE = "<script>alert(1)</script> | evil | <img src=x onerror=alert(1)>\n| injected | row |"


def finding(
    check_id: str,
    host: str,
    severity: Severity,
    message: str,
    *,
    key: str = "",
    evidence: dict[str, str] | None = None,
    baselined: bool = False,
    reason: str | None = None,
) -> Finding:
    return Finding(
        check_id=check_id,
        host=host,
        severity=severity,
        title=f"{check_id} title",
        message=message,
        key=key,
        evidence=evidence or {},
        remediation="Fix it | now",
        baselined=baselined,
        baseline_reason=reason,
    )


def sample_report(*, hostile: bool = False) -> ScanReport:
    msg = HOSTILE if hostile else "Server header leaks a version: nginx/1.25.3"
    results = [
        CheckResult(
            check_id="ORIGIN_EXPOSED",
            host="media.example.com",
            status="fail",
            findings=[
                finding(
                    "ORIGIN_EXPOSED",
                    "media.example.com",
                    Severity.CRITICAL,
                    "A record points at home IP 203.0.113.10",
                    key="203.0.113.10",
                    evidence={"ip": "203.0.113.10", "via": "record"},
                ),
                finding(
                    "ORIGIN_EXPOSED",
                    "media.example.com",
                    Severity.HIGH,
                    "Accepted: bypasses proxy on purpose",
                    key="203.0.113.11",
                    baselined=True,
                    reason="Media streaming must bypass the CF proxy",
                ),
            ],
        ),
        CheckResult(
            check_id="BANNER_LEAK",
            host="app.example.com",
            status="fail",
            findings=[
                finding("BANNER_LEAK", "app.example.com", Severity.LOW, msg, key="server"),
                finding(
                    "SECURITY_HEADERS",
                    "app.example.com",
                    Severity.INFO,
                    "No Content-Security-Policy header",
                    key="content-security-policy",
                ),
            ],
        ),
        CheckResult(check_id="TLS_EXPIRY", host="app.example.com", status="pass"),
        CheckResult(
            check_id="TLS_LEGACY_PROTOCOL",
            host="app.example.com",
            status="skipped",
            detail="cannot test legacy TLS locally",
        ),
        CheckResult(
            check_id="HTTPS_REDIRECT", host="app.example.com", status="error", detail="boom | <b>"
        ),
        CheckResult(
            check_id="CUSTOM_CHECK",
            host="old.example.com",
            status="fail",
            findings=[
                finding("CUSTOM_CHECK", "old.example.com", Severity.MEDIUM, "custom finding")
            ],
        ),
    ]
    return ScanReport(
        tool_version="0.0.0-test",
        started_at=NOW,
        finished_at=NOW,
        config_path="edgecheck.yaml",
        hosts=["app.example.com", "media.example.com", "old.example.com"],
        checks_run=["BANNER_LEAK", "ORIGIN_EXPOSED", "TLS_EXPIRY"],
        results=results,
        warnings=["baseline entry expired: <b>x</b> | y"],
    )


def check_golden(name: str, actual: str) -> None:
    path = GOLDEN / name
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.parent.mkdir(exist_ok=True)
        path.write_text(actual, encoding="utf-8")
    assert path.read_text(encoding="utf-8") == actual, (
        f"{name} differs; rerun with UPDATE_GOLDEN=1 if the change is intentional"
    )


@pytest.mark.parametrize(
    ("fmt", "golden"),
    [("markdown", "report.md"), ("json", "report.json"), ("sarif", "report.sarif.json")],
)
def test_golden(fmt: str, golden: str) -> None:
    check_golden(golden, get_reporter(fmt).render(sample_report()))


@pytest.mark.parametrize("fmt", ["markdown", "json", "sarif", "html"])
def test_render_is_deterministic(fmt: str) -> None:
    reporter = get_reporter(fmt)
    assert reporter.render(sample_report()) == reporter.render(sample_report())
    assert reporter.format == fmt


def test_json_summary_and_roundtrip() -> None:
    data = json.loads(get_reporter("json").render(sample_report()))
    assert data["summary"] == {
        "active": 4,
        "counts": {"critical": 1, "high": 0, "info": 1, "low": 1, "medium": 1},
        "hosts": 3,
        "max_severity": "critical",
        "suppressed": 1,
    }
    assert data["tool_version"] == "0.0.0-test"
    assert data["results"][0]["findings"][0]["fingerprint"]


def test_json_empty_report() -> None:
    empty = ScanReport(
        tool_version="0.0.0-test",
        started_at=NOW,
        finished_at=NOW,
        config_path="c.yaml",
        hosts=[],
        checks_run=[],
        results=[],
    )
    assert json.loads(get_reporter("json").render(empty))["summary"]["max_severity"] is None
    assert "No active findings." in get_reporter("markdown").render(empty)
    assert "No active findings." in get_reporter("html").render(empty)
    assert json.loads(get_reporter("sarif").render(empty))["runs"][0]["results"] == []


def test_sarif_structure() -> None:
    doc = json.loads(get_reporter("sarif").render(sample_report()))
    assert doc["version"] == "2.1.0"
    assert doc["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    run = doc["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "edgecheck"
    assert driver["version"] == "0.0.0-test"
    assert driver["informationUri"].startswith("https://")
    rules = driver["rules"]
    rule_ids = [r["id"] for r in rules]
    assert rule_ids == sorted(rule_ids)
    assert "ORIGIN_EXPOSED" in rule_ids
    assert "CUSTOM_CHECK" in rule_ids  # unregistered check still gets a rule
    for rule in rules:
        assert rule["shortDescription"]["text"]
        assert rule["fullDescription"]["text"]
        assert rule["help"]["text"]
        assert rule["help"]["markdown"]
        assert rule["properties"]["tags"] == ["security"]
        assert rule["properties"]["security-severity"] in set(SECURITY_SEVERITY.values())

    results = run["results"]
    assert len(results) == 5
    levels = {r["properties"]["severity"]: r["level"] for r in results}
    assert levels == {
        "critical": "error",
        "high": "error",
        "medium": "warning",
        "low": "note",
        "info": "note",
    }
    for r in results:
        assert r["ruleId"] in rule_ids
        assert rules[r["ruleIndex"]]["id"] == r["ruleId"]
        assert r["message"]["text"].startswith("[")
        loc = r["locations"][0]
        assert loc["physicalLocation"]["artifactLocation"]["uri"] == "edgecheck.yaml"
        assert loc["physicalLocation"]["region"]["startLine"] == 1
        assert loc["logicalLocations"][0]["kind"] == "resource"
        assert r["message"]["text"].startswith(f"[{loc['logicalLocations'][0]['name']}]")
        assert len(r["partialFingerprints"]["edgecheckFingerprint/v1"]) == 16
    suppressed = [r for r in results if "suppressions" in r]
    assert len(suppressed) == 1
    assert suppressed[0]["suppressions"] == [
        {"kind": "external", "justification": "Media streaming must bypass the CF proxy"}
    ]


def test_sarif_security_severity_values() -> None:
    assert SECURITY_SEVERITY == {
        Severity.CRITICAL: "9.5",
        Severity.HIGH: "8.0",
        Severity.MEDIUM: "5.5",
        Severity.LOW: "3.0",
        Severity.INFO: "1.0",
    }


def test_sarif_baselined_without_reason_has_default_justification() -> None:
    f = finding("CUSTOM_CHECK", "a.example.com", Severity.LOW, "m", baselined=True)
    report = sample_report().model_copy(
        update={
            "results": [CheckResult(check_id="CUSTOM_CHECK", host="a", status="fail", findings=[f])]
        }
    )
    doc = json.loads(get_reporter("sarif").render(report))
    assert doc["runs"][0]["results"][0]["suppressions"][0]["justification"] == "accepted risk"


# --- Markdown -------------------------------------------------------------------------


def test_md_escape_unit() -> None:
    assert md_escape("a|b") == "a\\|b"
    assert md_escape("<b>&") == "&lt;b&gt;&amp;"
    assert md_escape("x\r\ny\n\nz") == "x y z"
    assert md_escape("a\\|b") == "a\\\\\\|b"
    assert md_escape("[l](u) `c` *e* _u_ ~s~") == "\\[l\\](u) \\`c\\` \\*e\\* \\_u\\_ \\~s\\~"


def split_row(line: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def test_markdown_hostile_input_cannot_break_table_or_inject_html() -> None:
    hostile = sample_report(hostile=True)
    hostile = hostile.model_copy(update={"hosts": [*hostile.hosts, "<img src=x>|h"]})
    out = get_reporter("markdown").render(hostile)
    assert "<script" not in out
    assert "<img" not in out
    assert "<b>" not in out
    assert "&lt;script&gt;" in out
    assert "&lt;img src=x onerror=alert(1)&gt;" in out
    # Every table row in a table has the same number of unescaped cells as its header.
    width = 0
    for line in out.splitlines():
        if not line.startswith("|"):
            width = 0
            continue
        cells = split_row(line)
        if width == 0:
            width = len(cells)
        assert len(cells) == width, line
    # The injected "| injected | row |" never starts its own line.
    assert not any(line.lstrip().startswith("| injected") for line in out.splitlines())


def test_markdown_sections() -> None:
    out = get_reporter("markdown").render(sample_report())
    assert out.startswith("# edgecheck report")
    assert "### media\\.example" not in out  # dots are not escaped
    assert "### media.example.com" in out
    assert out.index("### app.example.com") < out.index("### media.example.com")
    assert "## Suppressed (accepted risk)" in out
    assert "Media streaming must bypass the CF proxy" in out
    assert "## Errors and skipped checks" in out
    assert "## Warnings" in out


# --- HTML -----------------------------------------------------------------------------


class _TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))


def parse_tags(html: str) -> list[tuple[str, dict[str, str | None]]]:
    parser = _TagCollector()
    parser.feed(html)
    return parser.tags


def test_html_escapes_hostile_message_and_host() -> None:
    hostile = sample_report(hostile=True)
    results = [
        *hostile.results,
        CheckResult(
            check_id="X_CHECK",
            host="<script>alert(2)</script>.example.com",
            status="fail",
            findings=[
                finding(
                    "X_CHECK",
                    "<script>alert(2)</script>.example.com",
                    Severity.LOW,
                    "m",
                    evidence={"<script>k</script>": "<script>v</script>"},
                )
            ],
        ),
    ]
    out = get_reporter("html").render(hostile.model_copy(update={"results": results}))
    assert "<script" not in out.lower()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
    assert "&lt;script&gt;alert(2)&lt;/script&gt;.example.com" in out
    assert "&lt;script&gt;k&lt;/script&gt;=&lt;script&gt;v&lt;/script&gt;" in out
    assert not any(tag == "img" for tag, _ in parse_tags(out))
    assert "&lt;b&gt;x&lt;/b&gt; | y" in out  # warning text escaped


def test_html_references_no_external_urls() -> None:
    out = get_reporter("html").render(sample_report())
    tags = parse_tags(out)
    names = {t for t, _ in tags}
    assert "script" not in names
    for tag, attrs in tags:
        if tag in {"link", "script", "img", "iframe", "source", "object", "embed"}:
            for attr in ("href", "src", "data"):
                value = (attrs.get(attr) or "").strip().lower()
                assert not value.startswith(("http:", "https:", "//")), (tag, attrs)
    assert not [t for t, _ in tags if t == "link"]
    assert re.search(r"https?://", out) is None
    assert "url(" not in out
    assert "@import" not in out
    assert "prefers-color-scheme: dark" in out
    assert "<details" in out


def test_template_is_packaged_and_found() -> None:
    template = resources.files("edgecheck").joinpath("templates/report.html.j2")
    assert template.is_file()
    pyproject = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert 'packages = ["src/edgecheck"]' in pyproject  # hatch wheel includes package data


# --- CLI wiring -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "needle"),
    [
        ("json", '"tool_version"'),
        ("markdown", "# edgecheck report"),
        ("sarif", '"version": "2.1.0"'),
        ("html", "<!DOCTYPE html>"),
    ],
)
def test_cli_formats(
    fmt: str, needle: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "build_probes", lambda cfg: make_fake_probes())
    cfg = tmp_path / "e.yaml"
    cfg.write_text(
        "domains: [example.com]\nsources: {cloudflare: {enabled: false}}\n", encoding="utf-8"
    )
    out = tmp_path / f"report.{fmt}"
    res = CliRunner().invoke(cli.app, ["scan", "-c", str(cfg), "-f", fmt, "-o", str(out)])
    assert res.exit_code == 0
    assert needle in out.read_text(encoding="utf-8")
