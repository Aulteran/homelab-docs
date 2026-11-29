from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import dns.exception
import dns.resolver
import pytest

from edgecheck.probes.base import ProbeError
from edgecheck.probes.dns import DnspythonResolver


class _Rdata:
    def __init__(self, text: str) -> None:
        self._text = text

    def to_text(self) -> str:
        return self._text


def _patch(probe: DnspythonResolver, result: Any) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def fake(name: str, rtype: str) -> Any:
        calls.append((name, rtype))
        if isinstance(result, Exception):
            raise result
        return result

    probe.resolver = SimpleNamespace(resolve=fake)  # type: ignore[assignment]
    return calls


async def test_resolve_returns_sorted_unique() -> None:
    probe = DnspythonResolver(["192.0.2.53"])
    calls = _patch(probe, [_Rdata("203.0.113.9"), _Rdata("203.0.113.1"), _Rdata("203.0.113.9")])
    assert await probe.resolve("app.example.com", "A") == ["203.0.113.1", "203.0.113.9"]
    assert calls == [("app.example.com", "A")]


@pytest.mark.parametrize("exc", [dns.resolver.NXDOMAIN(), dns.resolver.NoAnswer()])
async def test_nxdomain_and_noanswer_are_empty(exc: Exception) -> None:
    probe = DnspythonResolver(["192.0.2.53"])
    _patch(probe, exc)
    assert await probe.resolve("x.example.com", "AAAA") == []


@pytest.mark.parametrize(
    "exc", [dns.exception.Timeout(), dns.resolver.NoNameservers(), dns.exception.DNSException()]
)
async def test_failures_raise_probe_error(exc: Exception) -> None:
    probe = DnspythonResolver(["192.0.2.53"])
    _patch(probe, exc)
    with pytest.raises(ProbeError):
        await probe.resolve("x.example.com", "A")


def test_configuration() -> None:
    explicit = DnspythonResolver(["1.1.1.1", "9.9.9.9"], timeout=3.0)
    assert explicit.resolver.nameservers == ["1.1.1.1", "9.9.9.9"]
    assert explicit.resolver.lifetime == 3.0
    assert DnspythonResolver.from_config(["1.1.1.1"]).resolver.nameservers == ["1.1.1.1"]
    # "system" delegates to the OS configuration (no explicit nameserver override)
    assert isinstance(DnspythonResolver.from_config(["system"]), DnspythonResolver)
    assert isinstance(DnspythonResolver.from_config([]), DnspythonResolver)
