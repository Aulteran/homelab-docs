"""CLI tests (sync, CliRunner). Probes and collectors are faked; nothing touches the network."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from edgecheck import cli
from edgecheck.collectors.base import CollectorError, CollectorOutput
from edgecheck.config import STARTER_CONFIG
from edgecheck.engine import build_probes as real_build_probes
from edgecheck.redact import clear_secrets
from edgecheck.reporters import base as reporters_base
from tests.conftest import make_fake_probes

runner = CliRunner()
ORIGIN = "203.0.113.10"
TOKEN = "cf-test-token-XXXX"

CONFIG = f"""\
version: 1
domains: [example.com]
sources:
  cloudflare: {{enabled: false}}
  static:
    hosts:
      - name: app.example.com
        records:
          - {{type: A, content: {ORIGIN}, proxied: false}}
"""


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EDGECHECK_HOME_IPS", raising=False)
    monkeypatch.setattr(cli, "build_probes", lambda cfg: make_fake_probes())
    yield tmp_path
    clear_secrets()


@pytest.fixture
def cfg_file(tmp_path: Path) -> Path:
    p = tmp_path / "edgecheck.yaml"
    p.write_text(CONFIG, encoding="utf-8")
    return p


def run(*args: str):  # type: ignore[no-untyped-def]
    return runner.invoke(cli.app, list(args))


def test_scan_finding_exits_1_with_table(cfg_file: Path) -> None:
    res = run("scan", "-c", str(cfg_file))
    assert res.exit_code == 1
    assert "app.example.com" in res.output
    assert "ORIGIN_EXPOSED" in res.output
    assert "edgecheck summary" in res.output


def test_scan_fail_on_never_and_critical(cfg_file: Path) -> None:
    assert run("scan", "-c", str(cfg_file), "--fail-on", "never").exit_code == 0
    assert run("scan", "-c", str(cfg_file), "--fail-on", "critical").exit_code == 0
    assert run("scan", "-c", str(cfg_file), "--fail-on", "HIGH").exit_code == 1
    assert run("scan", "-c", str(cfg_file), "--fail-on", "bogus").exit_code == 2


def test_scan_clean_exits_0(cfg_file: Path) -> None:
    res = run("scan", "-c", str(cfg_file), "--only", "PRIVATE_IP_PUBLISHED")
    assert res.exit_code == 0
    assert "No active findings" in res.output


def test_missing_config_exits_2() -> None:
    res = run("scan", "-c", "nope.yaml")
    assert res.exit_code == 2
    assert "config file not found" in res.output


def test_invalid_config_exits_2(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text("domains: [example.com]\nbogus: 1\n", encoding="utf-8")
    res = run("scan", "-c", str(p))
    assert res.exit_code == 2
    assert "bogus" in res.output


def test_unknown_check_id_exits_2(cfg_file: Path) -> None:
    res = run("scan", "-c", str(cfg_file), "--only", "NOPE")
    assert res.exit_code == 2
    assert "NOPE" in res.output


def test_unimplemented_or_unknown_format_exits_2(
    cfg_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(reporters_base.REPORTER_MODULES, "sarif", "edgecheck.reporters.absent")
    res = run("scan", "-c", str(cfg_file), "-f", "sarif")
    assert res.exit_code == 2
    assert "not implemented yet" in res.output
    assert run("scan", "-c", str(cfg_file), "-f", "xml").exit_code == 2


def test_scan_output_file(cfg_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "report.txt"
    res = run("scan", "-c", str(cfg_file), "-o", str(out))
    assert res.exit_code == 1
    text = out.read_text(encoding="utf-8")
    assert "ORIGIN_EXPOSED" in text
    assert "\x1b[" not in text
    assert "ORIGIN_EXPOSED" not in res.output


def test_scan_output_unwritable(cfg_file: Path, tmp_path: Path) -> None:
    res = run("scan", "-c", str(cfg_file), "-o", str(tmp_path / "no-dir" / "r.txt"))
    assert res.exit_code == 2
    assert "cannot write" in res.output


def test_baseline_flags_conflict(cfg_file: Path) -> None:
    res = run("scan", "-c", str(cfg_file), "--baseline", "b.yaml", "--no-baseline")
    assert res.exit_code == 2


def test_baseline_then_scan_is_clean(cfg_file: Path, tmp_path: Path) -> None:
    res = run("baseline", "-c", str(cfg_file))
    assert res.exit_code == 0, res.output
    bl = tmp_path / ".edgecheck-baseline.yaml"
    text = bl.read_text(encoding="utf-8")
    assert "ORIGIN_EXPOSED" in text
    assert "TODO" in text
    scan = run("scan", "-c", str(cfg_file))
    assert scan.exit_code == 0
    assert "Suppressed by baseline: 1" in scan.output
    assert "TODO reason" in scan.output
    assert run("scan", "-c", str(cfg_file), "--no-baseline").exit_code == 1


def test_baseline_merge_and_overwrite(cfg_file: Path, tmp_path: Path) -> None:
    bl = tmp_path / "custom.yaml"
    bl.write_text(
        "version: 1\naccepted:\n  - {check: OTHER, host: x.example.com, reason: keep me}\n",
        encoding="utf-8",
    )
    assert run("baseline", "-c", str(cfg_file), "-o", str(bl)).exit_code == 0
    merged = bl.read_text(encoding="utf-8")
    assert "keep me" in merged
    assert "ORIGIN_EXPOSED" in merged
    assert run("baseline", "-c", str(cfg_file), "-o", str(bl), "--overwrite").exit_code == 0
    assert "keep me" not in bl.read_text(encoding="utf-8")
    assert run("scan", "-c", str(cfg_file), "--baseline", str(bl)).exit_code == 0


def test_baseline_malformed_exits_2(cfg_file: Path, tmp_path: Path) -> None:
    (tmp_path / ".edgecheck-baseline.yaml").write_text("- not a mapping\n", encoding="utf-8")
    assert run("scan", "-c", str(cfg_file)).exit_code == 2
    assert run("baseline", "-c", str(cfg_file)).exit_code == 2


def test_baseline_unwritable_exits_2(cfg_file: Path, tmp_path: Path) -> None:
    res = run("baseline", "-c", str(cfg_file), "-o", str(tmp_path / "no-dir" / "b.yaml"))
    assert res.exit_code == 2


def test_cloudflare_401_exits_2_without_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = tmp_path / "cf.yaml"
    p.write_text("domains: [example.com]\n", encoding="utf-8")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    with respx.mock(assert_all_called=False) as router:
        router.get(url__startswith="https://api.cloudflare.com/").mock(
            return_value=httpx.Response(401, json={"success": False})
        )
        res = run("scan", "-c", str(p), "-v")
    assert res.exit_code == 2
    assert "Cloudflare API rejected the token" in res.output
    assert TOKEN not in res.output


def test_missing_cloudflare_token_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = tmp_path / "cf.yaml"
    p.write_text("domains: [example.com]\n", encoding="utf-8")
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    assert run("scan", "-c", str(p)).exit_code == 2


def test_collector_error_message_is_redacted(
    cfg_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from edgecheck.redact import register_secret

    register_secret("hunter2-secret")

    class Bad:
        name = "bad"

        async def collect(self) -> CollectorOutput:
            raise CollectorError("failed with hunter2-secret inside")

    monkeypatch.setattr(cli, "build_collectors", lambda cfg, client: [Bad()])
    res = run("scan", "-c", str(cfg_file))
    assert res.exit_code == 2
    assert "hunter2-secret" not in res.output
    assert "***" in res.output


def test_refresh_cf_ranges_success_and_fallback(cfg_file: Path) -> None:
    with respx.mock() as router:
        router.get("https://www.cloudflare.com/ips-v4").mock(
            return_value=httpx.Response(200, text="104.16.0.0/13\n")
        )
        router.get("https://www.cloudflare.com/ips-v6").mock(
            return_value=httpx.Response(200, text="2606:4700::/32\n")
        )
        ok = run("scan", "-c", str(cfg_file), "--refresh-cf-ranges", "--fail-on", "never")
    assert ok.exit_code == 0
    assert "refresh failed" not in ok.output
    with respx.mock() as router:
        router.get(url__startswith="https://www.cloudflare.com/").mock(
            return_value=httpx.Response(500)
        )
        bad = run("scan", "-c", str(cfg_file), "--refresh-cf-ranges", "--fail-on", "never")
    assert bad.exit_code == 0
    assert "refresh failed" in bad.output
    assert "using bundled list" in bad.output


def test_no_probe_and_ports_selection(cfg_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    real = cli.select_checks

    def spy(cfg, **kw):  # type: ignore[no-untyped-def]
        out = real(cfg, **kw)
        seen.append([c.id for c in out])
        return out

    monkeypatch.setattr(cli, "select_checks", spy)
    run("scan", "-c", str(cfg_file), "--no-probe", "--fail-on", "never")
    run("scan", "-c", str(cfg_file), "--ports", "--fail-on", "never")
    run("scan", "-c", str(cfg_file), "--skip", "TLS_EXPIRY,TLS_INVALID", "--fail-on", "never")
    no_probe, ports, skipped = seen
    assert "TLS_EXPIRY" not in no_probe
    assert "ORIGIN_EXPOSED" in no_probe
    assert "RISKY_PORT_OPEN" in ports
    assert "TLS_EXPIRY" not in skipped
    assert "TLS_LEGACY_PROTOCOL" in skipped


def test_overrides_and_verbose(cfg_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    got = {}

    def spy(cfg):  # type: ignore[no-untyped-def]
        got["c"], got["t"] = cfg.scan.concurrency, cfg.scan.timeout
        return make_fake_probes()

    monkeypatch.setattr(cli, "build_probes", spy)
    res = run("scan", "-c", str(cfg_file), "--concurrency", "3", "--timeout", "2.5", "-v")
    assert res.exit_code == 1
    assert got == {"c": 3, "t": 2.5}
    assert "scanned 1 host(s)" in res.output


def test_error_result_shown_in_summary(cfg_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        async def resolve(self, name: str, rtype: str) -> list[str]:
            raise RuntimeError("dns exploded")

    probes = make_fake_probes()
    probes.dns = Broken()  # type: ignore[assignment]
    monkeypatch.setattr(cli, "build_probes", lambda cfg: probes)
    res = run("scan", "-c", str(cfg_file), "--fail-on", "never")
    assert res.exit_code == 0
    assert "RuntimeError" in res.output
    assert "Errors:" in res.output


def test_real_build_probes_importable() -> None:
    assert callable(real_build_probes)


# ---- init / checks / misc ------------------------------------------------------------


def test_init_writes_and_refuses_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "new.yaml"
    assert run("init", "--path", str(target)).exit_code == 0
    assert target.read_text(encoding="utf-8") == STARTER_CONFIG
    again = run("init", "--path", str(target))
    assert again.exit_code == 2
    assert "already exists" in again.output
    target.write_text("x", encoding="utf-8")
    assert run("init", "--path", str(target), "--force").exit_code == 0
    assert target.read_text(encoding="utf-8") == STARTER_CONFIG


def test_init_unwritable(tmp_path: Path) -> None:
    assert run("init", "--path", str(tmp_path / "no-dir" / "x.yaml")).exit_code == 2


def test_starter_config_scans(tmp_path: Path) -> None:
    run("init")
    # starter config needs a Cloudflare token; absent -> clean exit 2, not a traceback
    res = run("scan")
    assert res.exit_code == 2


def test_checks_table_and_markdown() -> None:
    table = run("checks")
    assert table.exit_code == 0
    assert "ORIGIN_EXPOSED" in table.output
    assert "RISKY_PORT_OPEN" in table.output
    md = run("checks", "--format", "markdown")
    assert md.exit_code == 0
    assert md.output.startswith("# Checks")
    assert md.output.endswith("\n")
    from edgecheck.checks import all_checks

    for c in all_checks():
        assert f"## {c.id}" in md.output
    assert "Requires: probe, --ports." in md.output
    assert run("checks", "-f", "html").exit_code == 2


def test_markdown_checks_is_deterministic() -> None:
    assert run("checks", "-f", "markdown").output == run("checks", "-f", "markdown").output


def test_help_lists_commands() -> None:
    out = run("--help").output
    for cmd in ("scan", "init", "checks", "baseline", "version"):
        assert cmd in out
