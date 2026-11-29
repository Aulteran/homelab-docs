"""Probe protocols and result dataclasses. Checks only ever see these."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

TlsErrorKind = Literal[
    "expired", "hostname_mismatch", "untrusted", "handshake", "timeout", "refused"
]


class ProbeError(Exception):
    """A probe could not complete (e.g. DNS timeout). Message must be safe to display."""


@dataclass(frozen=True)
class TlsInfo:
    ok: bool
    protocol: str | None = None
    not_after: datetime | None = None
    sans: tuple[str, ...] = ()
    error_kind: TlsErrorKind | None = None
    error_code: int | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class HttpResponseInfo:
    url: str
    status: int | None
    headers: Mapping[str, str]  # lowercase keys
    location: str | None = None
    body_snippet: str = ""  # first 4 KiB
    error: str | None = None  # "tls" | "timeout" | "refused" | message


class DnsResolver(Protocol):
    async def resolve(self, name: str, rtype: Literal["A", "AAAA"]) -> list[str]:
        """Return addresses; [] on NXDOMAIN/NoAnswer."""
        ...


class TlsProbe(Protocol):
    async def inspect(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> TlsInfo: ...

    async def accepts_legacy(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> bool | None:
        """True if TLS 1.0/1.1 is accepted; None if it cannot be tested."""
        ...


class HttpProbe(Protocol):
    async def fetch(
        self, url: str, *, connect_ip: str | None = None, follow_redirects: bool = False
    ) -> HttpResponseInfo: ...


class PortProbe(Protocol):
    async def is_open(self, ip: str, port: int) -> bool: ...


@dataclass
class Probes:
    dns: DnsResolver
    tls: TlsProbe
    http: HttpProbe
    ports: PortProbe
