"""Collector interface and shared helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

import httpx
from pydantic import BaseModel, Field

from edgecheck import __version__
from edgecheck.models import DnsRecord, ProxyHost

if TYPE_CHECKING:
    from edgecheck.config import EdgecheckConfig

KEPT_RECORD_TYPES = frozenset({"A", "AAAA", "CNAME"})


class CollectorOutput(BaseModel):
    records: list[DnsRecord] = Field(default_factory=list)
    proxy_hosts: list[ProxyHost] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CollectorError(Exception):
    """A collector failed. The message is already redacted; the CLI exits with code 2."""


class Collector(Protocol):
    name: str

    async def collect(self) -> CollectorOutput: ...


def normalize_name(name: str) -> str:
    """Lowercase and strip surrounding whitespace and a trailing dot."""
    return name.strip().lower().rstrip(".")


def make_api_client(cfg: EdgecheckConfig) -> httpx.AsyncClient:
    """Client for the Cloudflare/NPM APIs: verify=True, identifying UA, no logging hooks."""
    return httpx.AsyncClient(
        verify=True,
        timeout=cfg.scan.timeout,
        follow_redirects=False,
        headers={"User-Agent": f"edgecheck/{__version__}"},
    )


def build_collectors(cfg: EdgecheckConfig, client: httpx.AsyncClient) -> list[Collector]:
    """Instantiate the collectors enabled in the config (credentials are read lazily)."""
    from edgecheck.collectors.cloudflare import CloudflareCollector
    from edgecheck.collectors.npm import NpmCollector
    from edgecheck.collectors.static import StaticCollector

    collectors: list[Collector] = []
    if cfg.sources.cloudflare.enabled:
        collectors.append(CloudflareCollector(cfg, client))
    if cfg.sources.npm.enabled:
        collectors.append(NpmCollector(cfg, client))
    if cfg.sources.static.hosts:
        collectors.append(StaticCollector(cfg))
    return collectors
