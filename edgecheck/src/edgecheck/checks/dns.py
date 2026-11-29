"""DNS exposure checks: origin IP leaks and private addresses published in public DNS."""

from __future__ import annotations

import ipaddress
from typing import ClassVar

from edgecheck.checks.base import CheckContext, HostCheck, register
from edgecheck.ipranges import IpClass, classify_ip
from edgecheck.models import DnsRecord, Finding, Host, Severity

_ADDRESS_TYPES = ("A", "AAAA")
_PRIVATE_CLASSES = frozenset(
    {
        IpClass.PRIVATE,
        IpClass.CGNAT_TAILSCALE,
        IpClass.LOOPBACK,
        IpClass.LINK_LOCAL,
        IpClass.RESERVED,
    }
)


def _norm(ip: str) -> str:
    try:
        return str(ipaddress.ip_address(ip.strip()))
    except ValueError:
        return ip.strip()


def _norm_set(ips: list[str]) -> set[str]:
    return {_norm(i) for i in ips}


@register
class OriginExposed(HostCheck):
    id: ClassVar[str] = "ORIGIN_EXPOSED"
    title: ClassVar[str] = "Origin IP exposed in public DNS"
    severity: ClassVar[Severity] = Severity.HIGH
    rationale: ClassVar[str] = (
        "A public, non-Cloudflare IP in DNS lets anyone bypass the proxy (WAF, DDoS "
        "protection, hidden origin) and attack or fingerprint the origin directly. If the "
        "IP is your home address it also reveals where you live."
    )
    remediation: ClassVar[str] = (
        "Enable the orange-cloud proxy in Cloudflare DNS, or route via a tunnel/VPS edge. "
        "If the exposure is intentional, add the IP to policy.allowed_public_ips or "
        "accept it in the baseline."
    )
    needs_probe: ClassVar[bool] = False  # live resolution is optional (skipped by --no-probe)

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        allowed = _norm_set(ctx.config.policy.allowed_public_ips)
        home = _norm_set(ctx.config.effective_home_ips())
        found: dict[str, Finding] = {}

        def add(ip: str, message: str, evidence: dict[str, str]) -> None:
            nip = _norm(ip)
            if nip in found or nip in allowed or classify_ip(nip, ctx.cf) is not IpClass.PUBLIC:
                return
            is_home = nip in home
            if is_home:
                message += " Severity raised to critical by your IP policy."
            found[nip] = self.finding(
                host.name,
                message,
                key=nip,
                severity=Severity.CRITICAL if is_home else None,
                evidence=evidence,
            )

        # (a) DNS-only address records pointing straight at a public, non-Cloudflare IP.
        for rec in host.records:
            if rec.type in _ADDRESS_TYPES and rec.proxied is False:
                add(
                    rec.content,
                    f"{host.name} has a DNS-only {rec.type} record pointing at public IP "
                    f"{_norm(rec.content)}, exposing the origin. {self.remediation}",
                    {"ip": _norm(rec.content), "record": f"{rec.type} {rec.name}", "via": "record"},
                )

        # (b) Live public resolution of proxied hosts and DNS-only CNAMEs (e.g. DDNS).
        if ctx.probe_enabled and host.probeable:
            cname = self._dns_only_cname(host)
            if host.proxied or cname is not None:
                for ip in await ctx.public_ips(host):
                    if cname is not None:
                        record = f"CNAME {cname.name} -> {cname.content}"
                        what = f"DNS-only CNAME {cname.name} -> {cname.content}"
                    else:
                        record = f"{host.name} (proxied)"
                        what = "a proxied record"
                    add(
                        ip,
                        f"Public DNS for {host.name} ({what}) resolves to origin IP "
                        f"{_norm(ip)} instead of Cloudflare. {self.remediation}",
                        {"ip": _norm(ip), "record": record, "via": "resolution"},
                    )
        return [found[k] for k in sorted(found)]

    @staticmethod
    def _dns_only_cname(host: Host) -> DnsRecord | None:
        for rec in host.records:
            if rec.type == "CNAME" and rec.proxied is not True:
                return rec
        return None


@register
class PrivateIpPublished(HostCheck):
    id: ClassVar[str] = "PRIVATE_IP_PUBLISHED"
    title: ClassVar[str] = "Private or internal IP published in public DNS"
    severity: ClassVar[Severity] = Severity.MEDIUM
    rationale: ClassVar[str] = (
        "RFC1918, CGNAT/Tailscale, loopback and link-local addresses in public DNS leak "
        "internal network layout, break access for outside users and are often reused for "
        "DNS-rebinding attacks."
    )
    remediation: ClassVar[str] = (
        "Remove the record from public DNS and serve internal names from split-horizon or "
        "local DNS (or a Tailscale MagicDNS name) instead."
    )

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        found: dict[str, Finding] = {}

        def add(ip: str, message: str, evidence: dict[str, str]) -> None:
            nip = _norm(ip)
            if nip not in found and classify_ip(nip, ctx.cf) in _PRIVATE_CLASSES:
                found[nip] = self.finding(host.name, message, key=nip, evidence=evidence)

        for rec in host.records:
            if rec.type in _ADDRESS_TYPES:
                add(
                    rec.content,
                    f"{host.name} has an {rec.type} record pointing at non-public IP "
                    f"{_norm(rec.content)}. {self.remediation}",
                    {"ip": _norm(rec.content), "record": f"{rec.type} {rec.name}", "via": "record"},
                )
        if ctx.probe_enabled and host.probeable:
            for ip in await ctx.public_ips(host):
                add(
                    ip,
                    f"Public DNS for {host.name} resolves to non-public IP {_norm(ip)}. "
                    f"{self.remediation}",
                    {"ip": _norm(ip), "record": host.name, "via": "resolution"},
                )
        return [found[k] for k in sorted(found)]
