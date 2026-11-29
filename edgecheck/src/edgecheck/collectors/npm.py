"""Nginx Proxy Manager collector (read-only: token + proxy-hosts listing)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx
from pydantic import BaseModel, ConfigDict

from edgecheck import __version__
from edgecheck.collectors.base import CollectorError, CollectorOutput, normalize_name
from edgecheck.ipranges import IpClass, classify_ip
from edgecheck.models import ProxyHost
from edgecheck.redact import redact, register_secret

if TYPE_CHECKING:
    from edgecheck.config import EdgecheckConfig, NpmCredentials


def _to_bool(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _to_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _cert_id(value: object) -> int:
    """0, "new", None and unparseable values all mean "no certificate"."""
    return max(_to_int(value), 0)


def parse_expires(value: object) -> datetime | None:
    """Lenient ``expires_on`` parser; naive timestamps are treated as UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


class _ApiCertificate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    nice_name: str | None = None
    expires_on: object = None


class _ApiProxyHost(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    domain_names: list[str] = []
    forward_scheme: str = "http"
    forward_host: str = ""
    forward_port: int = 80
    enabled: object = True
    ssl_forced: object = False
    hsts_enabled: object = False
    block_exploits: object = False
    http2_support: object = False
    access_list_id: object = 0
    certificate_id: object = 0
    certificate: _ApiCertificate | None = None

    def normalize(self) -> ProxyHost:
        cert_id = _cert_id(self.certificate_id)
        cert = self.certificate if cert_id else None
        return ProxyHost(
            id=self.id,
            domain_names=[normalize_name(d) for d in self.domain_names],
            forward_scheme=self.forward_scheme,
            forward_host=self.forward_host,
            forward_port=self.forward_port,
            enabled=_to_bool(self.enabled),
            ssl_forced=_to_bool(self.ssl_forced),
            hsts_enabled=_to_bool(self.hsts_enabled),
            block_exploits=_to_bool(self.block_exploits),
            http2_support=_to_bool(self.http2_support),
            access_list_id=max(_to_int(self.access_list_id), 0),
            certificate_id=cert_id,
            cert_expires=parse_expires(cert.expires_on) if cert else None,
            cert_name=cert.nice_name if cert else None,
        )


def _plain_http_warning(url: str) -> str | None:
    parsed = httpx.URL(url)
    if parsed.scheme != "http":
        return None
    host = parsed.host.lower()
    if host == "localhost":
        return None
    if classify_ip(host) in {
        IpClass.PRIVATE,
        IpClass.CGNAT_TAILSCALE,
        IpClass.LOOPBACK,
        IpClass.LINK_LOCAL,
    }:
        return None
    return (
        "npm: URL uses plain http to a non-local host; credentials and the API token "
        "travel unencrypted (use https, a LAN address or Tailscale)"
    )


def _insecure_http_refusal(src_allows: bool, warning: str | None) -> str | None:
    """Warning text if plain http was explicitly allowed; raise if it was not."""
    if warning is None or src_allows:
        return warning
    raise CollectorError(
        "refusing to send NPM credentials over plain http to a non-local host; use an https:// "
        "URL (or a LAN/Tailscale address), or set sources.npm.allow_insecure_http: true to "
        "override at your own risk"
    )


class NpmCollector:
    name = "npm"

    def __init__(self, cfg: EdgecheckConfig, client: httpx.AsyncClient) -> None:
        self._cfg = cfg
        self._client = client

    async def collect(self) -> CollectorOutput:
        creds = self._cfg.npm_credentials()
        if creds is None:
            src = self._cfg.sources.npm
            raise CollectorError(
                f"NPM credentials not found: set ${src.url_env}, ${src.identity_env} and "
                f"${src.secret_env} or disable the npm source"
            )
        out = CollectorOutput()
        warning = _insecure_http_refusal(
            self._cfg.sources.npm.allow_insecure_http, _plain_http_warning(creds.url)
        )
        if warning:
            out.warnings.append(warning)
        if self._cfg.sources.npm.verify_tls:
            await self._collect_with(self._client, creds, out)
        else:
            out.warnings.append("npm: TLS verification is disabled (sources.npm.verify_tls)")
            async with httpx.AsyncClient(
                verify=False,  # noqa: S501  # explicit opt-out, typically a LAN self-signed cert
                timeout=self._cfg.scan.timeout,
                follow_redirects=False,
                headers={"User-Agent": f"edgecheck/{__version__}"},
            ) as client:
                await self._collect_with(client, creds, out)
        out.proxy_hosts.sort(key=lambda p: p.id)
        return out

    async def _collect_with(
        self, client: httpx.AsyncClient, creds: NpmCredentials, out: CollectorOutput
    ) -> None:
        token = await self._login(client, creds)
        try:
            resp = await client.get(
                f"{creds.url}/api/nginx/proxy-hosts",
                params={"expand": "certificate"},
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise CollectorError(redact(f"NPM API request failed ({type(exc).__name__})")) from None
        if resp.status_code in (401, 403):
            raise CollectorError("NPM API rejected the token")
        if resp.status_code >= 400:
            raise CollectorError(f"NPM API error: HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, list):
            raise CollectorError("NPM API returned an unexpected proxy-hosts response")
        for item in data:
            try:
                out.proxy_hosts.append(_ApiProxyHost.model_validate(item).normalize())
            except ValueError:
                out.warnings.append("npm: skipped a proxy host that could not be parsed")

    async def _login(self, client: httpx.AsyncClient, creds: NpmCredentials) -> str:
        payload: dict[str, Any] = {
            "identity": creds.identity.get_secret_value(),
            "secret": creds.secret.get_secret_value(),
        }
        try:
            resp = await client.post(f"{creds.url}/api/tokens", json=payload)
        except httpx.HTTPError as exc:
            raise CollectorError(redact(f"NPM API request failed ({type(exc).__name__})")) from None
        if resp.status_code in (400, 401, 403):
            raise CollectorError("NPM API rejected the credentials")
        if resp.status_code >= 400:
            raise CollectorError(f"NPM API error: HTTP {resp.status_code}")
        try:
            body = resp.json()
        except ValueError:
            body = None
        token = body.get("token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise CollectorError("NPM API did not return a token")
        register_secret(token)
        return token
