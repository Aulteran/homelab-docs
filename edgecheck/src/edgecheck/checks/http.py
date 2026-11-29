"""HTTP checks: HTTP-to-HTTPS redirect, security headers and version banner leaks."""

from __future__ import annotations

import re
from typing import ClassVar

from edgecheck.checks.base import CheckContext, HostCheck, SkipCheck, register
from edgecheck.checks.tls import probe_address
from edgecheck.models import Finding, Host, Severity
from edgecheck.probes.base import HttpResponseInfo

_REDIRECT_STATUSES = frozenset({301, 302, 307, 308})
_HSTS_MIN_AGE = 15552000  # 180 days
_MAX_AGE_RE = re.compile(r"max-age\s*=\s*\"?(\d+)", re.IGNORECASE)
_VERSION_RE = re.compile(r"\d+\.\d+")
_LEAK_HEADERS = ("x-powered-by", "x-aspnet-version", "x-aspnetmvc-version")


async def fetch_https(host: Host, ctx: CheckContext) -> HttpResponseInfo:
    """One shared (memoized by CachedProbes) HTTPS fetch of ``https://host/``."""
    address = await probe_address(host, ctx)
    return await ctx.probes.http.fetch(
        f"https://{host.name}/", connect_ip=address, follow_redirects=False
    )


@register
class HttpsRedirect(HostCheck):
    id: ClassVar[str] = "HTTPS_REDIRECT"
    title: ClassVar[str] = "HTTP does not redirect to HTTPS"
    severity: ClassVar[Severity] = Severity.MEDIUM
    rationale: ClassVar[str] = (
        "Plain HTTP that serves content (or redirects nowhere) lets a network attacker read "
        "or modify traffic and strip HTTPS from first visits."
    )
    remediation: ClassVar[str] = (
        "Redirect all HTTP requests to HTTPS with a 301/308 (Cloudflare: Always Use HTTPS; "
        "Nginx Proxy Manager: Force SSL)."
    )
    needs_probe: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        address = await probe_address(host, ctx)
        resp = await ctx.probes.http.fetch(
            f"http://{host.name}/", connect_ip=address, follow_redirects=False
        )
        if resp.error == "refused":
            return []  # no plain-HTTP listener
        if resp.error is not None or resp.status is None:
            raise SkipCheck(f"HTTP request failed ({resp.error or 'no response'})")
        location = resp.location or ""
        if resp.status in _REDIRECT_STATUSES and location.lower().startswith("https://"):
            return []
        detail = (
            f"status {resp.status}"
            if resp.status not in _REDIRECT_STATUSES
            else f"status {resp.status} to {location or 'no Location'}"
        )
        return [
            self.finding(
                host.name,
                f"http://{host.name}/ does not redirect to HTTPS ({detail}). {self.remediation}",
                evidence={"status": str(resp.status), "location": location},
            )
        ]


@register
class SecurityHeaders(HostCheck):
    id: ClassVar[str] = "SECURITY_HEADERS"
    title: ClassVar[str] = "Missing or weak HTTP security headers"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = (
        "Headers such as HSTS, X-Content-Type-Options, frame protection, Referrer-Policy "
        "and CSP harden browsers against downgrade, sniffing, clickjacking and data leaks."
    )
    remediation: ClassVar[str] = (
        "Add the missing headers at the reverse proxy or CDN (e.g. Strict-Transport-Security "
        "max-age=31536000, X-Content-Type-Options: nosniff, Referrer-Policy, and a CSP)."
    )
    needs_probe: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        resp = await fetch_https(host, ctx)
        if resp.error is not None or resp.status is None:
            raise SkipCheck(f"HTTPS fetch failed ({resp.error or 'no response'})")
        if resp.status >= 500:
            raise SkipCheck(f"server error {resp.status}")
        h = resp.headers
        out: list[Finding] = []

        def add(key: str, message: str, severity: Severity, **evidence: str) -> None:
            out.append(
                self.finding(
                    host.name,
                    f"{message} {self.remediation}",
                    key=key,
                    severity=severity,
                    evidence=evidence,
                )
            )

        hsts = h.get("strict-transport-security")
        if hsts is None:
            add(
                "strict-transport-security",
                f"{host.name} does not send Strict-Transport-Security.",
                Severity.MEDIUM,
            )
        else:
            m = _MAX_AGE_RE.search(hsts)
            age = int(m.group(1)) if m else 0
            if age < _HSTS_MIN_AGE:
                add(
                    "strict-transport-security",
                    f"HSTS max-age on {host.name} is {age}s, below {_HSTS_MIN_AGE}s.",
                    Severity.LOW,
                    value=hsts,
                )

        if h.get("x-content-type-options", "").strip().lower() != "nosniff":
            add(
                "x-content-type-options",
                f"{host.name} does not send X-Content-Type-Options: nosniff.",
                Severity.LOW,
            )

        csp = h.get("content-security-policy")
        if "x-frame-options" not in h and "frame-ancestors" not in (csp or "").lower():
            add(
                "x-frame-options",
                f"{host.name} has neither X-Frame-Options nor a CSP frame-ancestors directive.",
                Severity.LOW,
            )

        if "referrer-policy" not in h:
            add(
                "referrer-policy",
                f"{host.name} does not send a Referrer-Policy header.",
                Severity.LOW,
            )

        if csp is None:
            add(
                "content-security-policy",
                f"{host.name} does not send a Content-Security-Policy header.",
                Severity.INFO,
            )
        return out


@register
class BannerLeak(HostCheck):
    id: ClassVar[str] = "BANNER_LEAK"
    title: ClassVar[str] = "Server version banner disclosed"
    severity: ClassVar[Severity] = Severity.LOW
    rationale: ClassVar[str] = (
        "Version banners in Server, X-Powered-By and X-AspNet headers help attackers pick "
        "known exploits for the exact software you run."
    )
    remediation: ClassVar[str] = (
        "Remove or genericize the header (nginx: server_tokens off; proxy_hide_header "
        "X-Powered-By; or strip it at the CDN)."
    )
    needs_probe: ClassVar[bool] = True

    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]:
        resp = await fetch_https(host, ctx)
        if resp.error is not None or resp.status is None:
            raise SkipCheck(f"HTTPS fetch failed ({resp.error or 'no response'})")
        out: list[Finding] = []
        server = resp.headers.get("server")
        if server is not None and _VERSION_RE.search(server):
            out.append(self._leak(host, "server", server))
        for name in _LEAK_HEADERS:
            value = resp.headers.get(name)
            if value is not None:
                out.append(self._leak(host, name, value))
        return out

    def _leak(self, host: Host, header: str, value: str) -> Finding:
        return self.finding(
            host.name,
            f"{host.name} discloses software details via the {header} header ({value}). "
            f"{self.remediation}",
            key=header,
            evidence={"header": header, "value": value},
        )
