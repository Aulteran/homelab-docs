"""Nginx Proxy Manager hygiene checks.

These run on inventory hosts that have NPM proxy hosts attached (``needs_npm``). Disabled proxy
hosts are ignored. Findings are keyed by NPM proxy host id so several proxy hosts on one name
stay distinguishable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import ClassVar, Final

from edgecheck.checks.base import CheckContext, HostCheck, SkipCheck, register
from edgecheck.checks.tls import probe_address
from edgecheck.models import Finding, Host, ProxyHost, Severity

ADMIN_PORTS: Final = frozenset({81, 8006, 9000, 9443, 2375})
NPM_TITLE: Final = "<title>nginx proxy manager</title>"


def _enabled(host: Host) -> list[ProxyHost]:
    return sorted((p for p in host.proxy_hosts if p.enabled), key=lambda p: p.id)


def _has_cert(ph: ProxyHost) -> bool:
    return ph.certificate_id > 0


@register
class NpmSslNotForced(HostCheck):
    id: ClassVar[str] = "NPM_SSL_NOT_FORCED"
    title: ClassVar[str] = "NPM proxy host does not force HTTPS"
    severity: ClassVar[Severity] = Severity.MEDIUM
    rationale: ClassVar[str] = (
        "A proxy host without a certificate, or with a certificate but 'Force SSL' off, "
        "serves traffic (and cookies) over plain HTTP."
    )
    remediation: ClassVar[str] = (
        "In Nginx Proxy Manager, attach a certificate to the proxy host and enable 'Force SSL'."
    )
    needs_npm: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        out: list[Finding] = []
        for ph in _enabled(host):
            if not _has_cert(ph):
                why = "has no SSL certificate"
            elif not ph.ssl_forced:
                why = "has a certificate but 'Force SSL' is off"
            else:
                continue
            out.append(
                self.finding(
                    host.name,
                    f"NPM proxy host #{ph.id} for {host.name} {why}. {self.remediation}",
                    key=str(ph.id),
                    evidence={
                        "proxy_host_id": str(ph.id),
                        "certificate_id": str(ph.certificate_id),
                    },
                )
            )
        return out


@register
class NpmNoBlockExploits(HostCheck):
    id: ClassVar[str] = "NPM_NO_BLOCK_EXPLOITS"
    title: ClassVar[str] = "NPM 'Block Common Exploits' is off"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = (
        "The 'Block Common Exploits' option drops a set of well-known malicious request "
        "patterns before they reach the upstream application."
    )
    remediation: ClassVar[str] = (
        "Enable 'Block Common Exploits' on the proxy host in Nginx Proxy Manager."
    )
    needs_npm: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        return [
            self.finding(
                host.name,
                f"NPM proxy host #{ph.id} for {host.name} has 'Block Common Exploits' disabled. "
                f"{self.remediation}",
                key=str(ph.id),
                evidence={"proxy_host_id": str(ph.id)},
            )
            for ph in _enabled(host)
            if not ph.block_exploits
        ]


@register
class NpmNoHsts(HostCheck):
    id: ClassVar[str] = "NPM_NO_HSTS"
    title: ClassVar[str] = "NPM HSTS is not enabled"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = (
        "Without HSTS, browsers may attempt plain HTTP first and are open to SSL-stripping "
        "downgrade attacks on hostile networks."
    )
    remediation: ClassVar[str] = "Enable 'HSTS Enabled' on the proxy host in Nginx Proxy Manager."
    needs_npm: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        return [
            self.finding(
                host.name,
                f"NPM proxy host #{ph.id} for {host.name} has a certificate but HSTS is "
                f"disabled. {self.remediation}",
                key=str(ph.id),
                evidence={"proxy_host_id": str(ph.id)},
            )
            for ph in _enabled(host)
            if _has_cert(ph) and not ph.hsts_enabled
        ]


@register
class NpmAdminExposed(HostCheck):
    id: ClassVar[str] = "NPM_ADMIN_EXPOSED"
    title: ClassVar[str] = "Admin interface published through NPM"
    severity: ClassVar[Severity] = Severity.HIGH
    rationale: ClassVar[str] = (
        "Management UIs (NPM :81, Proxmox :8006, Portainer :9000/:9443, Docker API :2375) "
        "should never be reachable under a public hostname; they are prime targets."
    )
    remediation: ClassVar[str] = (
        "Remove the public proxy host and reach the admin interface over a VPN or LAN. If it "
        "must stay, attach an NPM access list and restrict by IP."
    )
    needs_npm: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        enabled = _enabled(host)
        out: list[Finding] = []
        for ph in enabled:
            if ph.forward_port not in ADMIN_PORTS:
                continue
            protected = ph.access_list_id > 0
            out.append(
                self.finding(
                    host.name,
                    f"NPM proxy host #{ph.id} publishes {host.name} -> {ph.forward_host}:"
                    f"{ph.forward_port}, a well-known admin port"
                    + (" (protected by an access list)." if protected else ".")
                    + f" {self.remediation}",
                    key=f"port:{ph.id}",
                    severity=Severity.LOW if protected else Severity.HIGH,
                    evidence={
                        "proxy_host_id": str(ph.id),
                        "forward_port": str(ph.forward_port),
                        "access_list_id": str(ph.access_list_id),
                    },
                )
            )
        # Live part: only for names NPM actually serves, and only when probing is allowed.
        if enabled and ctx.probe_enabled and host.probeable:
            try:
                address = await probe_address(host, ctx)
            except SkipCheck:
                return out
            resp = await ctx.probes.http.fetch(
                f"https://{host.name}/", connect_ip=address, follow_redirects=False
            )
            if NPM_TITLE in resp.body_snippet.lower():
                out.append(
                    self.finding(
                        host.name,
                        f"https://{host.name}/ serves the Nginx Proxy Manager admin UI. "
                        f"{self.remediation}",
                        key="title",
                        evidence={"address": address},
                    )
                )
        return out


@register
class NpmCertExpiry(HostCheck):
    id: ClassVar[str] = "NPM_CERT_EXPIRY"
    title: ClassVar[str] = "NPM origin certificate expiring soon"
    severity: ClassVar[Severity] = Severity.MEDIUM
    rationale: ClassVar[str] = (
        "For Cloudflare-proxied hosts the public certificate is Cloudflare's edge cert, so an "
        "expiring origin certificate in NPM stays invisible until the origin handshake fails."
    )
    remediation: ClassVar[str] = (
        "Renew the certificate in Nginx Proxy Manager and verify automatic renewal works."
    )
    needs_npm: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        thresholds = ctx.config.thresholds
        out: list[Finding] = []
        for ph in _enabled(host):
            expires = ph.cert_expires
            if expires is None:
                continue
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            days = (expires - ctx.now).days
            if days < thresholds.tls_fail_days:
                severity = Severity.HIGH
            elif days < thresholds.tls_warn_days:
                severity = Severity.MEDIUM
            else:
                continue
            out.append(self._finding(host.name, ph, expires, days, severity, ctx.now))
        return out

    def _finding(
        self,
        name: str,
        ph: ProxyHost,
        expires: datetime,
        days: int,
        severity: Severity,
        now: datetime,
    ) -> Finding:
        when = "has expired" if expires <= now else f"expires in {days} day(s)"
        cert = f" '{ph.cert_name}'" if ph.cert_name else ""
        return self.finding(
            name,
            f"The NPM origin certificate{cert} for {name} (proxy host #{ph.id}) {when} "
            f"({expires.date().isoformat()}). {self.remediation}",
            key=str(ph.id),
            severity=severity,
            evidence={
                "proxy_host_id": str(ph.id),
                "not_after": expires.isoformat(),
                "days_left": str(days),
            },
        )
