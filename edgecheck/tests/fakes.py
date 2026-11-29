"""Recording fakes for the probe protocols. No network access."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from edgecheck.probes.base import HttpResponseInfo, ProbeError, TlsInfo


class FakeResolver:
    """`answers` maps (name, rtype) -> addresses. Unknown names resolve to []."""

    def __init__(
        self,
        answers: Mapping[tuple[str, str], list[str]] | None = None,
        *,
        errors: Iterable[tuple[str, str]] = (),
    ) -> None:
        self.answers = dict(answers or {})
        self.errors = set(errors)
        self.calls: list[tuple[str, str]] = []

    async def resolve(self, name: str, rtype: Literal["A", "AAAA"]) -> list[str]:
        self.calls.append((name, rtype))
        if (name, rtype) in self.errors:
            raise ProbeError(f"fake DNS failure for {name}")
        return list(self.answers.get((name, rtype), []))


class FakeTlsProbe:
    """`infos` maps hostname -> TlsInfo; `legacy` maps hostname -> bool | None."""

    def __init__(
        self,
        infos: Mapping[str, TlsInfo] | None = None,
        legacy: Mapping[str, bool | None] | None = None,
        *,
        default: TlsInfo | None = None,
    ) -> None:
        self.infos = dict(infos or {})
        self.legacy = dict(legacy or {})
        self.default = default or TlsInfo(ok=False, error_kind="refused")
        self.inspect_calls: list[tuple[str, int, str | None]] = []
        self.legacy_calls: list[tuple[str, int, str | None]] = []

    async def inspect(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> TlsInfo:
        self.inspect_calls.append((hostname, port, address))
        return self.infos.get(hostname, self.default)

    async def accepts_legacy(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> bool | None:
        self.legacy_calls.append((hostname, port, address))
        return self.legacy.get(hostname)


class FakeHttpProbe:
    """`responses` maps exact URL -> HttpResponseInfo. Unknown URL -> error="refused"."""

    def __init__(self, responses: Mapping[str, HttpResponseInfo] | None = None) -> None:
        self.responses = dict(responses or {})
        self.calls: list[dict[str, Any]] = []

    async def fetch(
        self, url: str, *, connect_ip: str | None = None, follow_redirects: bool = False
    ) -> HttpResponseInfo:
        self.calls.append(
            {"url": url, "connect_ip": connect_ip, "follow_redirects": follow_redirects}
        )
        found = self.responses.get(url)
        if found is not None:
            return found
        return HttpResponseInfo(url=url, status=None, headers={}, error="refused")


class FakePortProbe:
    """`open` is the set of (ip, port) pairs that accept connections."""

    def __init__(self, open: Iterable[tuple[str, int]] = ()) -> None:
        self.open = set(open)
        self.calls: list[tuple[str, int]] = []

    async def is_open(self, ip: str, port: int) -> bool:
        self.calls.append((ip, port))
        return (ip, port) in self.open
