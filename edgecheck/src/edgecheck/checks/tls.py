"""TLS checks: certificate expiry, certificate validity and legacy protocol support."""

from __future__ import annotations

from typing import ClassVar

from edgecheck.checks.base import CheckContext, HostCheck, SkipCheck, register
from edgecheck.ipranges import IpClass, classify_ip
from edgecheck.models import Finding, Host, Severity
from edgecheck.probes.base import TlsInfo

_PROBEABLE_CLASSES = frozenset({IpClass.PUBLIC, IpClass.CLOUDFLARE})

_INVALID_KINDS = frozenset({"expired", "hostname_mismatch", "untrusted"})


async def probe_address(host: Host, ctx: CheckContext) -> str:
    """First publicly routable IP of ``host`` (IPv4 preferred); skips the check otherwise.

    DNS answers are attacker-influenced (a CNAME can point at 169.254.169.254 or RFC 1918
    space), so only PUBLIC and Cloudflare addresses are ever probed.
    """
    if not ctx.probe_enabled:
        raise SkipCheck("probing disabled")
    ips = [ip for ip in await ctx.public_ips(host) if classify_ip(ip, ctx.cf) in _PROBEABLE_CLASSES]
    if not ips:
        raise SkipCheck("does not resolve publicly")
    return ips[0]


async def _inspect(host: Host, ctx: CheckContext) -> TlsInfo:
    address = await probe_address(host, ctx)
    return await ctx.probes.tls.inspect(host.name, 443, address=address)


@register
class TlsExpiry(HostCheck):
    id: ClassVar[str] = "TLS_EXPIRY"
    title: ClassVar[str] = "TLS certificate expiring soon"
    severity: ClassVar[Severity] = Severity.MEDIUM
    rationale: ClassVar[str] = (
        "An expired certificate breaks every HTTPS client and trains users to click through "
        "warnings. Auto-renewal failures usually show up as a certificate nearing expiry."
    )
    remediation: ClassVar[str] = (
        "Renew the certificate and verify that automatic renewal (ACME client, Cloudflare "
        "edge certificate or Nginx Proxy Manager) is working."
    )
    needs_probe: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        info = await _inspect(host, ctx)
        if info.not_after is None:
            raise SkipCheck(f"no certificate expiry available ({info.error_kind or 'unknown'})")
        days = (info.not_after - ctx.now).days
        thresholds = ctx.config.thresholds
        if days < thresholds.tls_fail_days:
            severity = Severity.HIGH
        elif days < thresholds.tls_warn_days:
            severity = Severity.MEDIUM
        else:
            return []
        when = "has expired" if info.not_after <= ctx.now else f"expires in {days} day(s)"
        return [
            self.finding(
                host.name,
                f"The TLS certificate for {host.name} {when} "
                f"({info.not_after.date().isoformat()}). {self.remediation}",
                severity=severity,
                evidence={"not_after": info.not_after.isoformat(), "days_left": str(days)},
            )
        ]


@register
class TlsInvalid(HostCheck):
    id: ClassVar[str] = "TLS_INVALID"
    title: ClassVar[str] = "TLS certificate is invalid"
    severity: ClassVar[Severity] = Severity.HIGH
    rationale: ClassVar[str] = (
        "Certificates that are expired, issued for another name or signed by an untrusted "
        "CA fail verification, so clients either refuse to connect or learn to ignore errors."
    )
    remediation: ClassVar[str] = (
        "Install a certificate from a trusted CA that covers the hostname and has not expired."
    )
    needs_probe: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        info = await _inspect(host, ctx)
        if info.ok:
            return []
        kind = info.error_kind
        if kind not in _INVALID_KINDS:
            raise SkipCheck(f"TLS not testable ({kind or 'unknown error'})")
        evidence: dict[str, str] = {"error_kind": kind}
        if info.error_code is not None:
            evidence["error_code"] = str(info.error_code)
        if info.error_message:
            evidence["error_message"] = info.error_message
        return [
            self.finding(
                host.name,
                f"TLS certificate verification for {host.name} failed ({kind}). {self.remediation}",
                key=kind,
                evidence=evidence,
            )
        ]


@register
class TlsLegacyProtocol(HostCheck):
    id: ClassVar[str] = "TLS_LEGACY_PROTOCOL"
    title: ClassVar[str] = "Legacy TLS protocol accepted"
    severity: ClassVar[Severity] = Severity.MEDIUM
    rationale: ClassVar[str] = (
        "TLS 1.0 and 1.1 are deprecated (RFC 8996) and vulnerable to downgrade and "
        "cipher attacks. Cloudflare zones default to a minimum of TLS 1.0."
    )
    remediation: ClassVar[str] = (
        "Set the minimum TLS version to 1.2 (Cloudflare: SSL/TLS > Edge Certificates > "
        "Minimum TLS Version; nginx: ssl_protocols TLSv1.2 TLSv1.3)."
    )
    needs_probe: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        address = await probe_address(host, ctx)
        legacy = await ctx.probes.tls.accepts_legacy(host.name, 443, address=address)
        if legacy is None:
            raise SkipCheck("legacy TLS support could not be tested")
        if not legacy:
            return []
        return [
            self.finding(
                host.name,
                f"{host.name} accepts TLS 1.0/1.1 connections. {self.remediation}",
                key="legacy",
                evidence={"address": address},
            )
        ]
