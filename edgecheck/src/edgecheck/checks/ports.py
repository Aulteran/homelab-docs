"""Opt-in exposed-port check (``--ports``).

Safety contract (each point is tested):
* targets are only IPs from the inventory's own *unproxied* A/AAAA records, deduplicated;
* only PUBLIC addresses: never private/CGNAT/loopback/link-local, Cloudflare or
  ``policy.allowed_public_ips``;
* the port list is the fixed ``RISKY_PORTS`` map (not configurable);
* each (ip, port) is connected to at most once, with concurrency <= 4.
"""

from __future__ import annotations

import asyncio
import ipaddress
from typing import ClassVar, Final

from edgecheck.checks.base import CheckContext, InventoryCheck, SkipCheck, register
from edgecheck.ipranges import IpClass, classify_ip
from edgecheck.models import Finding, Severity
from edgecheck.probes.base import ProbeError

RISKY_PORTS: Final = {
    81: "NPM admin",
    2375: "Docker API (unauthenticated)",
    8006: "Proxmox VE",
    9000: "Portainer",
    9443: "Portainer HTTPS",
}
MAX_CONCURRENCY: Final = 4
_DOCKER_PORT: Final = 2375


def _norm(ip: str) -> str | None:
    try:
        return str(ipaddress.ip_address(ip.strip()))
    except ValueError:
        return None


@register
class RiskyPortOpen(InventoryCheck):
    id: ClassVar[str] = "RISKY_PORT_OPEN"
    title: ClassVar[str] = "Risky management port open on a public IP"
    severity: ClassVar[Severity] = Severity.HIGH
    rationale: ClassVar[str] = (
        "Admin and API ports (NPM 81, Docker 2375, Proxmox 8006, Portainer 9000/9443) "
        "reachable from the internet are routinely scanned and exploited."
    )
    remediation: ClassVar[str] = (
        "Close the port on the router/firewall (or bind it to LAN/VPN only) and publish "
        "services through the Cloudflare proxy or a tunnel instead."
    )
    needs_probe: ClassVar[bool] = True
    opt_in: ClassVar[bool] = True

    def targets(self, ctx: CheckContext) -> dict[str, list[str]]:
        """Deduped public non-CF IPs from unproxied A/AAAA records -> sorted host names."""
        allowed = {n for i in ctx.config.policy.allowed_public_ips if (n := _norm(i))}
        found: dict[str, set[str]] = {}
        for host in ctx.inventory.sorted_hosts():
            for rec in host.records:
                if rec.type not in ("A", "AAAA") or rec.proxied is not False:
                    continue
                ip = _norm(rec.content)
                if ip is None or ip in allowed or classify_ip(ip, ctx.cf) is not IpClass.PUBLIC:
                    continue
                found.setdefault(ip, set()).add(host.name)
        return {ip: sorted(found[ip]) for ip in sorted(found, key=ipaddress.ip_address)}

    async def run_inventory(self, ctx: CheckContext) -> list[Finding]:
        if not ctx.probe_enabled:
            raise SkipCheck("probing disabled")
        targets = self.targets(ctx)
        pairs = [(ip, port) for ip in targets for port in sorted(RISKY_PORTS)]
        sem = asyncio.Semaphore(MAX_CONCURRENCY)

        async def probe(ip: str, port: int) -> bool:
            async with sem:
                try:
                    return await ctx.probes.ports.is_open(ip, port)
                except ProbeError:
                    return False

        results = await asyncio.gather(*(probe(ip, port) for ip, port in pairs))
        out: list[Finding] = []
        for (ip, port), is_open in zip(pairs, results, strict=True):
            if not is_open:
                continue
            hosts = targets[ip]
            service = RISKY_PORTS[port]
            out.append(
                self.finding(
                    hosts[0],
                    f"TCP port {port} ({service}) is open on {ip}, published by "
                    f"{', '.join(hosts)}. {self.remediation}",
                    key=f"{ip}:{port}",
                    severity=Severity.CRITICAL if port == _DOCKER_PORT else None,
                    evidence={
                        "ip": ip,
                        "port": str(port),
                        "service": service,
                        "hosts": ",".join(hosts),
                    },
                )
            )
        return out
