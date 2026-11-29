from __future__ import annotations

from datetime import timedelta

import pytest

from edgecheck.checks.base import SkipCheck
from edgecheck.checks.tls import TlsExpiry, TlsInvalid, TlsLegacyProtocol
from edgecheck.models import Finding, Severity
from edgecheck.probes.base import ProbeError, TlsInfo
from tests.conftest import FIXED_NOW, make_ctx, make_fake_probes, make_host
from tests.fakes import FakeResolver, FakeTlsProbe

NAME = "app.example.com"
IP = "203.0.113.10"
V6 = "2001:db8::1"


def probes(tls: FakeTlsProbe, *, v4: list[str] | None = None, v6: list[str] | None = None):  # type: ignore[no-untyped-def]
    dns = FakeResolver({(NAME, "A"): [IP] if v4 is None else v4, (NAME, "AAAA"): v6 or []})
    return make_fake_probes(dns=dns, tls=tls)


async def run(check, tls: FakeTlsProbe, **kw) -> list[Finding]:  # type: ignore[no-untyped-def]
    host = make_host(NAME)
    ctx = make_ctx([host], probes=probes(tls, **kw))
    return await check.run(host, ctx)


def info(days: float) -> TlsInfo:
    return TlsInfo(ok=True, protocol="TLSv1.3", not_after=FIXED_NOW + timedelta(days=days))


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (60, None),
        (21, None),
        (20, Severity.MEDIUM),
        (7, Severity.MEDIUM),
        (6, Severity.HIGH),
        (-3, Severity.HIGH),
    ],
)
async def test_expiry_thresholds(days: int, expected: Severity | None) -> None:
    tls = FakeTlsProbe({NAME: info(days)})
    findings = await run(TlsExpiry(), tls)
    assert [f.severity for f in findings] == ([expected] if expected else [])
    assert tls.inspect_calls == [(NAME, 443, IP)]
    if expected:
        assert findings[0].check_id == "TLS_EXPIRY"


async def test_expiry_expired_message_and_custom_thresholds() -> None:
    f = (await run(TlsExpiry(), FakeTlsProbe({NAME: info(-3)})))[0]
    assert "has expired" in f.message
    host = make_host(NAME)
    from tests.conftest import make_config

    cfg = make_config(thresholds={"tls_warn_days": 40, "tls_fail_days": 30})
    ctx = make_ctx([host], probes=probes(FakeTlsProbe({NAME: info(35)})), config=cfg)
    assert [x.severity for x in await TlsExpiry().run(host, ctx)] == [Severity.MEDIUM]


async def test_expiry_skips_without_expiry() -> None:
    with pytest.raises(SkipCheck):
        await run(TlsExpiry(), FakeTlsProbe({NAME: TlsInfo(ok=False, error_kind="refused")}))


async def test_no_public_ip_skips() -> None:
    for check in (TlsExpiry(), TlsInvalid(), TlsLegacyProtocol()):
        with pytest.raises(SkipCheck, match="does not resolve publicly"):
            await run(check, FakeTlsProbe(), v4=[])


async def test_probe_disabled_skips() -> None:
    host = make_host(NAME)
    ctx = make_ctx([host], probe_enabled=False)
    with pytest.raises(SkipCheck):
        await TlsExpiry().run(host, ctx)


async def test_prefers_ipv4_and_dns_error_propagates() -> None:
    tls = FakeTlsProbe({NAME: info(90)})
    await run(TlsExpiry(), tls, v6=[V6])
    assert tls.inspect_calls[0][2] == IP
    host = make_host(NAME)
    dns = FakeResolver(errors=[(NAME, "A")])
    ctx = make_ctx([host], probes=make_fake_probes(dns=dns))
    with pytest.raises(ProbeError):
        await TlsExpiry().run(host, ctx)


@pytest.mark.parametrize("kind", ["expired", "hostname_mismatch", "untrusted"])
async def test_invalid_kinds(kind: str) -> None:
    bad = TlsInfo(ok=False, error_kind=kind, error_code=10, error_message="boom")  # type: ignore[arg-type]
    findings = await run(TlsInvalid(), FakeTlsProbe({NAME: bad}))
    assert len(findings) == 1
    f = findings[0]
    assert (f.severity, f.key, f.evidence["error_kind"]) == (Severity.HIGH, kind, kind)
    assert f.evidence["error_code"] == "10"


async def test_invalid_without_code_and_valid_pass() -> None:
    bad = TlsInfo(ok=False, error_kind="untrusted")
    f = (await run(TlsInvalid(), FakeTlsProbe({NAME: bad})))[0]
    assert "error_code" not in f.evidence
    assert await run(TlsInvalid(), FakeTlsProbe({NAME: info(90)})) == []


@pytest.mark.parametrize("kind", ["refused", "timeout", "handshake"])
async def test_invalid_untestable_skips(kind: str) -> None:
    with pytest.raises(SkipCheck):
        await run(TlsInvalid(), FakeTlsProbe({NAME: TlsInfo(ok=False, error_kind=kind)}))  # type: ignore[arg-type]


async def test_legacy() -> None:
    tls = FakeTlsProbe(legacy={NAME: True})
    findings = await run(TlsLegacyProtocol(), tls)
    assert [f.severity for f in findings] == [Severity.MEDIUM]
    assert tls.legacy_calls == [(NAME, 443, IP)]
    assert await run(TlsLegacyProtocol(), FakeTlsProbe(legacy={NAME: False})) == []
    with pytest.raises(SkipCheck):
        await run(TlsLegacyProtocol(), FakeTlsProbe(legacy={NAME: None}))


def test_metadata() -> None:
    for c in (TlsExpiry, TlsInvalid, TlsLegacyProtocol):
        assert c.needs_probe is True
