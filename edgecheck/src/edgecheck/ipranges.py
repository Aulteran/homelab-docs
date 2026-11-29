"""Cloudflare edge IP ranges and IP classification."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from enum import StrEnum
from importlib import resources
from typing import Final

import httpx

IPv4Net = ipaddress.IPv4Network
IPv6Net = ipaddress.IPv6Network
IPNetwork = IPv4Net | IPv6Net
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

CF_IPS_V4_URL: Final = "https://www.cloudflare.com/ips-v4"
CF_IPS_V6_URL: Final = "https://www.cloudflare.com/ips-v6"


class RangesError(Exception):
    """Raised when Cloudflare ranges cannot be loaded or validated."""


class IpClass(StrEnum):
    CLOUDFLARE = "cloudflare"
    PRIVATE = "private"
    CGNAT_TAILSCALE = "cgnat_tailscale"
    LOOPBACK = "loopback"
    LINK_LOCAL = "link_local"
    PUBLIC = "public"
    INVALID = "invalid"


def _nets(*cidrs: str) -> tuple[IPNetwork, ...]:
    return tuple(ipaddress.ip_network(c) for c in cidrs)


_LOOPBACK = _nets("127.0.0.0/8", "::1/128")
_LINK_LOCAL = _nets("169.254.0.0/16", "fe80::/10")
# Checked before PRIVATE: the Tailscale ULA prefix lives inside fc00::/7.
_CGNAT_TAILSCALE = _nets("100.64.0.0/10", "fd7a:115c:a1e0::/48")
_PRIVATE = _nets(
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "fc00::/7",
    "0.0.0.0/8",
    "::/128",
)


def _parse_ip(ip: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(ip.strip())
    except ValueError:
        return None


def _in_any(addr: IPAddress, nets: Iterable[IPNetwork]) -> bool:
    return any(addr.version == n.version and addr in n for n in nets)


def _parse_cidrs(text: str, version: int, source: str) -> list[IPNetwork]:
    nets: list[IPNetwork] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            net = ipaddress.ip_network(line, strict=True)
        except ValueError:
            raise RangesError(f"{source}: invalid CIDR {line!r}") from None
        if net.version != version:
            raise RangesError(f"{source}: expected IPv{version} CIDR, got {line!r}")
        nets.append(net)
    if not nets:
        raise RangesError(f"{source}: no CIDR ranges found")
    return nets


class CloudflareRanges:
    """Set of Cloudflare edge networks."""

    def __init__(self, networks: Iterable[IPNetwork]) -> None:
        self._networks: tuple[IPNetwork, ...] = tuple(networks)

    @property
    def networks(self) -> tuple[IPNetwork, ...]:
        return self._networks

    @classmethod
    def bundled(cls) -> CloudflareRanges:
        text = resources.files("edgecheck").joinpath("data/cloudflare_ips.txt").read_text("utf-8")
        nets = [
            ipaddress.ip_network(line.strip())
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        return cls(nets)

    @classmethod
    async def fetch(cls, client: httpx.AsyncClient) -> CloudflareRanges:
        """Fetch the published ranges; raise RangesError on any failure or bad data."""
        nets: list[IPNetwork] = []
        for url, version in ((CF_IPS_V4_URL, 4), (CF_IPS_V6_URL, 6)):
            try:
                resp = await client.get(url)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise RangesError(f"could not fetch {url}: {type(exc).__name__}") from None
            nets.extend(_parse_cidrs(resp.text, version, url))
        return cls(nets)

    @classmethod
    async def fetch_or_bundled(
        cls, client: httpx.AsyncClient
    ) -> tuple[CloudflareRanges, str | None]:
        """Try a live refresh; fall back to the bundled list with a warning message."""
        try:
            return await cls.fetch(client), None
        except RangesError as exc:
            return cls.bundled(), f"Cloudflare range refresh failed ({exc}); using bundled list"

    def contains(self, ip: str) -> bool:
        addr = _parse_ip(ip)
        return addr is not None and _in_any(addr, self._networks)


_bundled_cache: CloudflareRanges | None = None


def classify_ip(ip: str, cf: CloudflareRanges | None = None) -> IpClass:
    """Classify an IP string. Uses the bundled Cloudflare ranges unless `cf` is given."""
    global _bundled_cache
    addr = _parse_ip(ip)
    if addr is None:
        return IpClass.INVALID
    if _in_any(addr, _LOOPBACK):
        return IpClass.LOOPBACK
    if _in_any(addr, _LINK_LOCAL):
        return IpClass.LINK_LOCAL
    if _in_any(addr, _CGNAT_TAILSCALE):
        return IpClass.CGNAT_TAILSCALE
    if _in_any(addr, _PRIVATE):
        return IpClass.PRIVATE
    if cf is None:
        if _bundled_cache is None:
            _bundled_cache = CloudflareRanges.bundled()
        cf = _bundled_cache
    if cf.contains(ip):
        return IpClass.CLOUDFLARE
    return IpClass.PUBLIC
