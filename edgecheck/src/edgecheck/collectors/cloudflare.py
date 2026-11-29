"""Cloudflare DNS collector (read-only: Zone:Read + DNS:Read)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import httpx

from edgecheck.collectors.base import (
    KEPT_RECORD_TYPES,
    CollectorError,
    CollectorOutput,
    normalize_name,
)
from edgecheck.models import DnsRecord
from edgecheck.redact import redact

if TYPE_CHECKING:
    from pydantic import SecretStr

    from edgecheck.config import EdgecheckConfig

API_BASE = "https://api.cloudflare.com/client/v4"
MAX_CONCURRENCY = 4
_MAX_PAGES = 1000


def _zone_matches(zone: str, domains: list[str]) -> bool:
    return any(zone == d or zone.endswith("." + d) or d.endswith("." + zone) for d in domains)


class CloudflareCollector:
    name = "cloudflare"

    def __init__(self, cfg: EdgecheckConfig, client: httpx.AsyncClient) -> None:
        self._cfg = cfg
        self._client = client
        self._sem = asyncio.Semaphore(MAX_CONCURRENCY)

    async def collect(self) -> CollectorOutput:
        token = self._cfg.cloudflare_token()
        if token is None:
            env = self._cfg.sources.cloudflare.token_env
            raise CollectorError(
                f"Cloudflare token not found: set ${env} (or sources.cloudflare.token_file) "
                "or disable the cloudflare source"
            )
        out = CollectorOutput()
        zones = await self._zones(token)
        wanted = self._select_zones(zones, out)
        results = await asyncio.gather(*(self._zone_records(token, z) for z in wanted))
        for records in results:
            out.records.extend(records)
        return out

    def _select_zones(
        self, zones: list[tuple[str, str]], out: CollectorOutput
    ) -> list[tuple[str, str]]:
        explicit = [normalize_name(z) for z in self._cfg.sources.cloudflare.zones]
        domains = [normalize_name(d) for d in self._cfg.domains]
        if explicit:
            chosen = [(zid, zn) for zid, zn in zones if zn in explicit]
            found = {zn for _, zn in chosen}
            for missing in sorted(set(explicit) - found):
                out.warnings.append(f"cloudflare: zone {missing} not visible to this token")
        else:
            chosen = [(zid, zn) for zid, zn in zones if _zone_matches(zn, domains)]
        if not chosen:
            out.warnings.append("cloudflare: no zones matched the configured domains")
        return sorted(chosen, key=lambda z: z[1])

    async def _get(self, token: SecretStr, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{API_BASE}{path}"
        headers = {"Authorization": f"Bearer {token.get_secret_value()}"}
        async with self._sem:
            try:
                resp = await self._client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                raise CollectorError(
                    redact(f"Cloudflare API request failed ({type(exc).__name__})")
                ) from None
        if resp.status_code in (401, 403):
            raise CollectorError("Cloudflare API rejected the token (needs Zone:Read + DNS:Read)")
        try:
            body = resp.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise CollectorError(
                f"Cloudflare API returned an unexpected response ({resp.status_code})"
            )
        if body.get("success") is False or resp.status_code >= 400:
            errors = body.get("errors") or []
            msgs = [str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors]
            detail = "; ".join(msgs) or f"HTTP {resp.status_code}"
            raise CollectorError(redact(f"Cloudflare API error: {detail}"))
        return body

    async def _paginate(self, token: SecretStr, path: str, per_page: int) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while page <= _MAX_PAGES:
            body = await self._get(token, path, {"per_page": per_page, "page": page})
            result = body.get("result") or []
            items.extend(r for r in result if isinstance(r, dict))
            info = body.get("result_info") or {}
            total = info.get("total_pages", 1) if isinstance(info, dict) else 1
            if not isinstance(total, int) or page >= total:
                break
            page += 1
        return items

    async def _zones(self, token: SecretStr) -> list[tuple[str, str]]:
        raw = await self._paginate(token, "/zones", 50)
        return [
            (str(z["id"]), normalize_name(str(z["name"])))
            for z in raw
            if z.get("id") and z.get("name")
        ]

    async def _zone_records(self, token: SecretStr, zone: tuple[str, str]) -> list[DnsRecord]:
        zone_id, zone_name = zone
        raw = await self._paginate(token, f"/zones/{zone_id}/dns_records", 100)
        records: list[DnsRecord] = []
        for r in raw:
            rtype = str(r.get("type", "")).upper()
            if rtype not in KEPT_RECORD_TYPES or not r.get("name") or not r.get("content"):
                continue
            content = str(r["content"]).strip()
            if rtype == "CNAME":
                content = normalize_name(content)
            records.append(
                DnsRecord(
                    name=normalize_name(str(r["name"])),
                    type=rtype,
                    content=content,
                    proxied=bool(r.get("proxied", False)),
                    zone=zone_name,
                    source="cloudflare",
                )
            )
        return records
