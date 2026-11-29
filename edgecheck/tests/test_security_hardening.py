"""Regression tests for the independent security review (findings 1-11).

Each test fails against the pre-hardening code.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from rich.console import Console
from typer.testing import CliRunner

from edgecheck import cli
from edgecheck.checks.base import SkipCheck
from edgecheck.checks.http import BannerLeak, HttpsRedirect
from edgecheck.checks.ports import RiskyPortOpen
from edgecheck.checks.tls import TlsExpiry, TlsInvalid, TlsLegacyProtocol, probe_address
from edgecheck.collectors.base import CollectorOutput
from edgecheck.config import ConfigError, load_config
from edgecheck.inventory import build_inventory
from edgecheck.ipranges import IpClass, classify_ip
from edgecheck.models import (
    CheckResult,
    DnsRecord,
    Finding,
    ScanReport,
    Severity,
    is_valid_hostname,
    mask_report_ips,
    sanitize_text,
)
from edgecheck.probes.base import HttpResponseInfo, Probes, TlsInfo
from edgecheck.probes.cache import CachedProbes, Throttle
from edgecheck.probes.http import HttpxProbe, make_http_client
from edgecheck.redact import IpMasker, clear_secrets
from edgecheck.reporters import render_terminal
from tests.conftest import FIXED_NOW, make_config, make_ctx, make_fake_probes, make_host
from tests.fakes import FakeHttpProbe, FakePortProbe, FakeResolver, FakeTlsProbe

ROOT = Path(__file__).resolve().parents[1]
NAME = "app.example.com"
PUBLIC = "203.0.113.10"
runner = CliRunner()

# --------------------------------------------------------------------------- 1. probe targets


def _ctx_resolving(*ips: str) -> tuple[Any, FakeTlsProbe, FakeHttpProbe]:
    v4 = [i for i in ips if ":" not in i]
    v6 = [i for i in ips if ":" in i]
    tls = FakeTlsProbe({NAME: TlsInfo(ok=True)}, {NAME: False})
    http = FakeHttpProbe()
    probes = make_fake_probes(
        dns=FakeResolver({(NAME, "A"): v4, (NAME, "AAAA"): v6}), tls=tls, http=http
    )
    return make_ctx([make_host(NAME)], probes=probes), tls, http


@pytest.mark.parametrize(
    "ip",
    [
        "169.254.169.254",
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.1",
        "100.64.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "fd00::1",
        "224.0.0.1",
    ],
)
@pytest.mark.parametrize("check", [TlsExpiry, TlsInvalid, TlsLegacyProtocol, HttpsRedirect])
async def test_checks_never_probe_non_public_dns_answers(ip: str, check: Any) -> None:
    ctx, tls, http = _ctx_resolving(ip)
    with pytest.raises(SkipCheck, match="does not resolve publicly"):
        await check().run(make_host(NAME), ctx)
    assert tls.inspect_calls == [] and tls.legacy_calls == [] and http.calls == []


async def test_probe_address_skips_private_answers_but_keeps_public_and_cloudflare() -> None:
    ctx, _, _ = _ctx_resolving("10.0.0.5", "169.254.169.254", PUBLIC)
    assert await probe_address(make_host(NAME), ctx) == PUBLIC
    ctx, _, _ = _ctx_resolving("10.0.0.5", "104.16.0.1")
    assert await probe_address(make_host(NAME), ctx) == "104.16.0.1"


# --------------------------------------------------------------------------- 6. classify_ip


@pytest.mark.parametrize(
    ("ip", "expected"),
    [
        ("::ffff:127.0.0.1", IpClass.LOOPBACK),
        ("::ffff:10.0.0.1", IpClass.PRIVATE),
        ("::ffff:169.254.169.254", IpClass.LINK_LOCAL),
        ("::ffff:100.64.0.1", IpClass.CGNAT_TAILSCALE),
        ("::ffff:8.8.8.8", IpClass.PUBLIC),
        ("::ffff:104.16.0.1", IpClass.CLOUDFLARE),
        ("64:ff9b::7f00:1", IpClass.LOOPBACK),
        ("64:ff9b::a00:1", IpClass.PRIVATE),
        ("64:ff9b::808:808", IpClass.PUBLIC),
        ("2002:7f00:1::", IpClass.LOOPBACK),
        ("2002:808:808::", IpClass.PUBLIC),
        ("224.0.0.1", IpClass.RESERVED),
        ("239.255.255.250", IpClass.RESERVED),
        ("ff02::1", IpClass.RESERVED),
        ("255.255.255.255", IpClass.RESERVED),
        ("240.0.0.1", IpClass.RESERVED),
        ("198.18.0.1", IpClass.RESERVED),
        ("198.51.100.7", IpClass.PUBLIC),  # RFC 5737 documentation ranges stay PUBLIC (fixtures)
        ("192.0.2.1", IpClass.PUBLIC),
        ("2001:db8::1", IpClass.PUBLIC),
    ],
)
def test_classify_ip_unwraps_and_rejects_non_global(ip: str, expected: IpClass) -> None:
    assert classify_ip(ip) is expected


def test_risky_port_check_ignores_mapped_loopback_and_multicast() -> None:
    from edgecheck.models import DnsRecord

    def rec(ip: str) -> DnsRecord:
        return DnsRecord(
            name="x.example.com", type="AAAA", content=ip, proxied=False, source="static"
        )

    host = make_host(
        "x.example.com",
        records=[rec("::ffff:127.0.0.1"), rec("::ffff:10.0.0.1"), rec("ff02::1"), rec(PUBLIC)],
    )
    ctx = make_ctx([host])
    assert list(RiskyPortOpen().targets(ctx)) == [PUBLIC]


# --------------------------------------------------------------------------- 2. IP masking


def test_ip_masker_is_stable_and_leaks_nothing() -> None:
    m = IpMasker()
    text = f"{PUBLIC} then 2001:db8::1, ::ffff:10.0.0.1. Again {PUBLIC}:443 at 12:30:45 v1.2.3"
    out = m.mask(text)
    assert out == "[ip-1] then [ip-2], [ip-3]. Again [ip-1]:443 at 12:30:45 v1.2.3"


def _report() -> ScanReport:
    f = Finding(
        check_id="ORIGIN_EXPOSED",
        host=NAME,
        severity=Severity.HIGH,
        title="t",
        message=f"{NAME} resolves to origin IP {PUBLIC} (and 2001:db8::7).",
        key=PUBLIC,
        evidence={"ip": PUBLIC, "address": "2001:db8::7"},
        remediation="fix",
    )
    return ScanReport(
        tool_version="0",
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        config_path="c.yaml",
        hosts=[NAME],
        checks_run=["ORIGIN_EXPOSED"],
        results=[
            CheckResult(check_id="ORIGIN_EXPOSED", host=NAME, status="fail", findings=[f]),
            CheckResult(check_id="X", host=NAME, status="error", detail=f"boom {PUBLIC}"),
        ],
        warnings=[f"npm saw {PUBLIC}"],
    )


def test_mask_report_ips_covers_every_field_and_fingerprint() -> None:
    original = _report()
    masked = mask_report_ips(original)
    dumped = masked.model_dump_json()
    assert PUBLIC not in dumped and "2001:db8::7" not in dumped
    (f,) = masked.active_findings()
    assert f.key == "[ip-1]" and f.evidence == {"ip": "[ip-1]", "address": "[ip-2]"}
    # The fingerprint no longer depends on the real IP, so it cannot be brute-forced.
    assert f.fingerprint != original.active_findings()[0].fingerprint
    assert PUBLIC in original.model_dump_json()  # original untouched


@pytest.fixture
def _cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EDGECHECK_HOME_IPS", raising=False)
    monkeypatch.setattr(cli, "build_probes", lambda cfg: make_fake_probes())
    cfg = tmp_path / "edgecheck.yaml"
    cfg.write_text(
        f"""\
version: 1
domains: [example.com]
sources:
  cloudflare: {{enabled: false}}
  static:
    hosts:
      - name: app.example.com
        records:
          - {{type: A, content: {PUBLIC}, proxied: false}}
""",
        encoding="utf-8",
    )
    yield tmp_path
    clear_secrets()


@pytest.mark.parametrize("fmt", ["json", "markdown", "sarif", "html", "table"])
def test_cli_redact_ips_masks_every_format(_cli_env: Path, fmt: str) -> None:
    plain = runner.invoke(cli.app, ["scan", "-f", fmt, "--no-probe", "--fail-on", "never"])
    assert PUBLIC in plain.output  # sanity: without the flag the IP is there
    masked = runner.invoke(
        cli.app, ["scan", "-f", fmt, "--no-probe", "--fail-on", "never", "--redact-ips"]
    )
    assert masked.exit_code == 0
    assert PUBLIC not in masked.output
    assert "ip-1" in masked.output


def test_cli_redact_ips_masks_output_file(_cli_env: Path) -> None:
    out = _cli_env / "r.json"
    res = runner.invoke(
        cli.app, ["scan", "-f", "json", "-o", str(out), "--no-probe", "--redact-ips"]
    )
    assert res.exit_code == 1
    assert PUBLIC not in out.read_text(encoding="utf-8")


def test_example_workflow_is_privacy_safe() -> None:
    text = (ROOT / "docs" / "examples" / "github-workflow.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    steps = wf["jobs"]["scan"]["steps"]
    runs = "\n".join(str(s.get("run", "")) for s in steps)
    assert "GITHUB_STEP_SUMMARY" not in runs, "reports contain origin IPs; no public summary"
    scans = [s for s in steps if "edgecheck scan" in str(s.get("run", ""))]
    assert scans and all("--redact-ips" in s["run"] for s in scans)


# --------------------------------------------------------------------------- 5. workflow


def test_example_workflow_scopes_token_and_pins_install() -> None:
    wf = yaml.safe_load((ROOT / "docs" / "examples" / "github-workflow.yml").read_text("utf-8"))
    job = wf["jobs"]["scan"]
    assert "env" not in job, "the token must not be exposed to every step"
    steps = job["steps"]
    with_token = [s for s in steps if "CLOUDFLARE_API_TOKEN" in (s.get("env") or {})]
    assert with_token and all("edgecheck scan" in s["run"] for s in with_token)
    install = next(s for s in steps if "pipx install" in str(s.get("run", "")))
    assert "@<" in install["run"], "install line must be pinned to a tag or commit placeholder"
    for step in steps:
        if "uses" in step:
            assert "@<" in step["uses"], "third-party actions must be pinned by SHA placeholder"


# --------------------------------------------------------------------------- 3. secrets


def test_typer_app_has_no_pretty_exceptions() -> None:
    assert cli.app.pretty_exceptions_enable is False
    assert cli.app.pretty_exceptions_show_locals is False


def test_token_file_with_bom_and_newline_is_cleaned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    tok = tmp_path / "tok"
    tok.write_bytes(b"\xef\xbb\xbfabc_DEF-123\r\n")
    cfg = make_config(sources={"cloudflare": {"token_file": str(tok)}})
    secret = cfg.cloudflare_token()
    assert secret is not None and secret.get_secret_value() == "abc_DEF-123"
    clear_secrets()


@pytest.mark.parametrize("bad", ["abc def", 'abc"def', "tokén"])
def test_invalid_token_is_rejected_without_echo(
    bad: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    tok = tmp_path / "tok"
    tok.write_text(bad, encoding="utf-8")
    cfg = make_config(sources={"cloudflare": {"token_file": str(tok)}})
    with pytest.raises(ConfigError) as ei:
        cfg.cloudflare_token()
    assert bad not in str(ei.value) and bad.split()[0] not in str(ei.value)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", bad)
    with pytest.raises(ConfigError):
        cfg.cloudflare_token()


def test_cli_unexpected_exception_prints_type_only(_cli_env: Path) -> None:
    secret = "Bearer SUPER-SECRET-TOKEN-1234"

    class Boom:
        name = "boom"

        async def collect(self) -> CollectorOutput:
            raise RuntimeError(secret)

    original = cli.build_collectors
    cli.build_collectors = lambda cfg, client: [Boom()]  # type: ignore[assignment]
    try:
        res = runner.invoke(cli.app, ["scan", "--no-probe"])
    finally:
        cli.build_collectors = original
    assert res.exit_code == 2
    assert "SUPER-SECRET" not in res.output and "RuntimeError" in res.output
    assert res.exception is None or isinstance(res.exception, SystemExit)


# --------------------------------------------------------------------------- 4. escapes


@pytest.mark.parametrize(
    "dirty",
    ["\x1b[2Jboom", "\x1b]52;c;AAAA\x07x", "a‮b⁦c", "x\x9b31m", "tab\tnew\nline"],
)
def test_sanitize_text_strips_escapes_and_controls(dirty: str) -> None:
    clean = sanitize_text(dirty)
    assert not any(ord(c) < 0x20 and c != " " for c in clean)
    assert "\x1b" not in clean and "\x9b" not in clean and "‮" not in clean


def test_sanitize_text_caps_length() -> None:
    out = sanitize_text("a" * 500, 200)
    assert len(out) == 200 and out.endswith("…")


def test_finding_sanitizes_message_evidence_key_and_reason() -> None:
    f = Finding(
        check_id="X",
        host="h.example.com",
        severity=Severity.LOW,
        title="t",
        message="m\x1b]52;c;AAAA\x07 " + "z" * 5000,
        key="k\x1b[2J",
        evidence={"v\x1b": "val\x1b[31m" + "y" * 1000},
        baseline_reason="r\x1b[2J",
    )
    assert "\x1b" not in f.model_dump_json().replace("\\u001b", "\x1b")
    assert "\\u001b" not in f.model_dump_json()
    assert len(f.message) <= 1000 and all(len(v) <= 200 for v in f.evidence.values())
    assert f.key == "k[2J" and f.baseline_reason == "r[2J"


async def test_banner_leak_header_with_escape_codes_cannot_reach_terminal() -> None:
    evil = "nginx/1.2\x1b]52;c;ZXZpbA==\x07\x1b[2J" + "A" * 3000
    http = FakeHttpProbe(
        {
            f"https://{NAME}/": HttpResponseInfo(
                url=f"https://{NAME}/", status=200, headers={"server": evil, "x-powered-by": evil}
            )
        }
    )
    ctx = make_ctx(
        [make_host(NAME)],
        probes=make_fake_probes(dns=FakeResolver({(NAME, "A"): [PUBLIC]}), http=http),
    )
    findings = await BannerLeak().run(make_host(NAME), ctx)
    assert findings
    report = ScanReport(
        tool_version="0",
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        config_path="c",
        hosts=[NAME],
        checks_run=["BANNER_LEAK"],
        results=[CheckResult(check_id="BANNER_LEAK", host=NAME, status="fail", findings=findings)],
        warnings=["w\x1b[2J"],
    )
    import io

    buf = io.StringIO()
    render_terminal(report, Console(file=buf, force_terminal=True, width=120))
    assert "\x1b]52" not in buf.getvalue() and "\x1b[2J" not in buf.getvalue()
    assert all(len(f.message) < 1100 for f in findings)


# --------------------------------------------------------------------------- 7. HTTP deadline


async def test_http_probe_has_overall_deadline() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    probe = HttpxProbe(httpx.AsyncClient(transport=httpx.MockTransport(slow)), total_timeout=0.05)
    info = await asyncio.wait_for(probe.fetch("https://app.example.com/"), 2)
    assert info.error == "timeout" and info.status is None


def test_http_client_requests_identity_encoding() -> None:
    assert make_http_client().headers["accept-encoding"] == "identity"


# --------------------------------------------------------------------------- 11. redirects, -o


def _redirecting(location: str) -> tuple[HttpxProbe, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(301, headers={"Location": location})

    return HttpxProbe(httpx.AsyncClient(transport=httpx.MockTransport(handler))), seen


@pytest.mark.parametrize(
    "location",
    [
        "https://app.example.com:8443/x",  # other port
        "http://app.example.com:8080/x",
        "https://app.example.com:80/",
        "https://other.example.com/",
        "ftp://app.example.com/",
    ],
)
async def test_redirect_to_other_port_scheme_or_host_is_not_followed(location: str) -> None:
    probe, seen = _redirecting(location)
    info = await probe.fetch("https://app.example.com/", follow_redirects=True)
    assert info.status == 301 and len(seen) == 1


async def test_https_to_http_downgrade_is_not_followed() -> None:
    probe, seen = _redirecting("http://app.example.com/")
    info = await probe.fetch("https://app.example.com/", follow_redirects=True)
    assert info.status == 301 and len(seen) == 1


@pytest.mark.parametrize("location", ["http://[::1/", "https://app.example.com:99999999/", "//["])
async def test_invalid_redirect_target_does_not_crash(location: str) -> None:
    probe, seen = _redirecting(location)
    info = await probe.fetch("https://app.example.com/", follow_redirects=True)
    assert info.error in (None, "RemoteProtocolError") and len(seen) == 1


def test_output_file_refuses_symlink(_cli_env: Path) -> None:
    target = _cli_env / "precious.txt"
    target.write_text("keep me", encoding="utf-8")
    link = _cli_env / "report.json"
    link.symlink_to(target)
    res = runner.invoke(cli.app, ["scan", "-f", "json", "-o", str(link), "--no-probe"])
    assert res.exit_code == 2 and "symlink" in res.output
    assert target.read_text(encoding="utf-8") == "keep me"


def test_baseline_and_init_refuse_symlink(_cli_env: Path) -> None:
    target = _cli_env / "precious.txt"
    target.write_text("keep me", encoding="utf-8")
    link = _cli_env / "link.yaml"
    link.symlink_to(target)
    res = runner.invoke(cli.app, ["baseline", "--no-probe", "--overwrite", "-o", str(link)])
    assert res.exit_code == 2 and "symlink" in res.output
    res = runner.invoke(cli.app, ["init", "--path", str(link), "--force"])
    assert res.exit_code == 2 and "symlink" in res.output
    assert target.read_text(encoding="utf-8") == "keep me"


# --------------------------------------------------------------------------- 8. hostnames


@pytest.mark.parametrize(
    "name",
    [
        "evil.com/.example.com",
        "a b.example.com",
        "x@evil.com.example.com",
        "a..example.com",
        "-a.example.com",
        "a.example.com:443",
        "a.example.com\n",
        "a" * 64 + ".example.com",
        ("a." * 130) + "example.com",
        "exámple.example.com",
        "*.*.example.com",
        "example",
    ],
)
def test_invalid_hostnames_rejected(name: str) -> None:
    assert not is_valid_hostname(name)


@pytest.mark.parametrize(
    "name", ["example.com", "app.example.com", "*.example.com", "_dmarc.example.com", "a-b.c.io"]
)
def test_valid_hostnames_accepted(name: str) -> None:
    assert is_valid_hostname(name)


def test_inventory_drops_invalid_names_with_warning() -> None:
    def rec(name: str) -> DnsRecord:
        return DnsRecord(name=name, type="A", content=PUBLIC, source="cloudflare")

    out = CollectorOutput(records=[rec("evil.com/.example.com"), rec("ok.example.com")])
    warnings: list[str] = []
    inv = build_inventory([out], make_config(), warnings)
    assert list(inv.hosts) == ["ok.example.com"]
    assert warnings and "1 name(s)" in warnings[0] and "evil" not in warnings[0]


def test_config_rejects_invalid_domains(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("domains: ['evil.com/.example.com']\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="domains"):
        load_config(p)


# --------------------------------------------------------------------------- 9. throttling


class _Http:
    def __init__(self) -> None:
        self.active = 0
        self.peak = 0

    async def fetch(
        self, url: str, *, connect_ip: str | None = None, follow_redirects: bool = False
    ) -> HttpResponseInfo:
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        return HttpResponseInfo(url=url, status=200, headers={})


def _cached(http: _Http, per_host: int) -> CachedProbes:
    bundle = Probes(
        dns=FakeResolver(),
        tls=FakeTlsProbe(),
        http=http,
        ports=FakePortProbe(),  # type: ignore[arg-type]
    )
    return CachedProbes(bundle, Throttle(32, per_host))


async def test_throttle_is_per_connect_ip_not_per_hostname() -> None:
    http = _Http()
    cached = _cached(http, 1)
    await asyncio.gather(
        *(cached.http.fetch(f"https://h{i}.example.com/", connect_ip=PUBLIC) for i in range(6))
    )
    assert http.peak == 1


async def test_throttle_still_parallel_across_distinct_ips() -> None:
    http = _Http()
    cached = _cached(http, 1)
    await asyncio.gather(
        *(
            cached.http.fetch(f"https://h{i}.example.com/", connect_ip=f"203.0.113.{i}")
            for i in range(4)
        )
    )
    assert http.peak == 4


async def test_tls_throttle_keyed_by_address() -> None:
    active = 0
    peak = 0

    class SlowTls(FakeTlsProbe):
        async def inspect(
            self, hostname: str, port: int = 443, *, address: str | None = None
        ) -> TlsInfo:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.02)
            active -= 1
            return TlsInfo(ok=True)

    bundle = Probes(dns=FakeResolver(), tls=SlowTls(), http=FakeHttpProbe(), ports=FakePortProbe())
    cached = CachedProbes(bundle, Throttle(32, 1))
    await asyncio.gather(
        *(cached.tls.inspect(f"h{i}.example.com", 443, address=PUBLIC) for i in range(5))
    )
    assert peak == 1


@pytest.mark.parametrize(
    "scan", [{"concurrency": 65}, {"per_host": 9}, {"timeout": 61}, {"concurrency": 0}]
)
def test_scan_config_bounds(scan: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        make_config(scan=scan)


def test_scan_config_accepts_upper_bounds() -> None:
    cfg = make_config(scan={"concurrency": 64, "per_host": 8, "timeout": 60})
    assert (cfg.scan.concurrency, cfg.scan.per_host, cfg.scan.timeout) == (64, 8, 60)


def test_cli_rejects_out_of_range_overrides(_cli_env: Path) -> None:
    assert runner.invoke(cli.app, ["scan", "--concurrency", "65"]).exit_code == 2
    assert runner.invoke(cli.app, ["scan", "--timeout", "61"]).exit_code == 2


# --------------------------------------------------------------------------- 10. npm flag


def test_npm_allow_insecure_http_defaults_false() -> None:
    assert make_config().sources.npm.allow_insecure_http is False
    cfg = make_config(sources={"npm": {"allow_insecure_http": True}})
    assert cfg.sources.npm.allow_insecure_http is True


def test_json_output_has_no_control_characters(_cli_env: Path) -> None:
    res = runner.invoke(cli.app, ["scan", "-f", "json", "--no-probe", "--fail-on", "never"])
    json.loads(res.output)
