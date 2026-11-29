from __future__ import annotations

import asyncio

import pytest

from edgecheck.probes.base import HttpResponseInfo, ProbeError, Probes, TlsInfo
from edgecheck.probes.cache import CachedProbes, Throttle
from tests.fakes import FakeHttpProbe, FakePortProbe, FakeResolver, FakeTlsProbe


class SlowHttp:
    def __init__(self) -> None:
        self.calls = 0
        self.active = 0
        self.peak = 0

    async def fetch(
        self, url: str, *, connect_ip: str | None = None, follow_redirects: bool = False
    ) -> HttpResponseInfo:
        self.calls += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        return HttpResponseInfo(url=url, status=200, headers={})


def _bundle(http: object | None = None) -> Probes:
    return Probes(
        dns=FakeResolver({("a.example.com", "A"): ["203.0.113.1"]}),
        tls=FakeTlsProbe({"a.example.com": TlsInfo(ok=True)}, {"a.example.com": True}),
        http=http or FakeHttpProbe(),  # type: ignore[arg-type]
        ports=FakePortProbe({("203.0.113.1", 81)}),
    )


async def test_concurrent_identical_http_calls_share_one_inner_call() -> None:
    http = SlowHttp()
    cached = CachedProbes(_bundle(http), Throttle(8, 2))
    results = await asyncio.gather(
        *(cached.http.fetch("https://a.example.com/", connect_ip="203.0.113.1") for _ in range(2))
    )
    assert http.calls == 1
    assert results[0] is results[1]
    await cached.http.fetch("https://a.example.com/", connect_ip="203.0.113.1")
    assert http.calls == 1  # memoized afterwards too
    await cached.http.fetch("https://a.example.com/", connect_ip="203.0.113.2")
    await cached.http.fetch("https://a.example.com/", follow_redirects=True)
    assert http.calls == 3  # different args are different keys


async def test_all_probe_kinds_memoized() -> None:
    inner = _bundle()
    cached = CachedProbes(inner, Throttle())
    assert isinstance(cached, Probes)
    for _ in range(2):
        assert await cached.dns.resolve("a.example.com", "A") == ["203.0.113.1"]
        assert (await cached.tls.inspect("a.example.com", address="203.0.113.1")).ok
        assert await cached.tls.accepts_legacy("a.example.com") is True
        assert (await cached.http.fetch("https://a.example.com/")).error == "refused"
        assert await cached.ports.is_open("203.0.113.1", 81) is True
    assert len(inner.dns.calls) == 1  # type: ignore[attr-defined]
    assert len(inner.tls.inspect_calls) == 1  # type: ignore[attr-defined]
    assert len(inner.tls.legacy_calls) == 1  # type: ignore[attr-defined]
    assert len(inner.ports.calls) == 1  # type: ignore[attr-defined]


async def test_dns_result_copy_is_isolated_and_errors_cached() -> None:
    inner = Probes(
        dns=FakeResolver(
            {("a.example.com", "A"): ["203.0.113.1"]}, errors=[("b.example.com", "A")]
        ),
        tls=FakeTlsProbe(),
        http=FakeHttpProbe(),
        ports=FakePortProbe(),
    )
    cached = CachedProbes(inner, Throttle())
    first = await cached.dns.resolve("a.example.com", "A")
    first.append("mutated")
    assert await cached.dns.resolve("a.example.com", "A") == ["203.0.113.1"]
    for _ in range(2):
        with pytest.raises(ProbeError):
            await cached.dns.resolve("b.example.com", "A")
    assert inner.dns.calls.count(("b.example.com", "A")) == 1  # type: ignore[attr-defined]


async def test_per_host_limit_enforced() -> None:
    http = SlowHttp()
    cached = CachedProbes(_bundle(http), Throttle(global_limit=8, per_host_limit=2))
    await asyncio.gather(*(cached.http.fetch(f"https://a.example.com/{i}") for i in range(6)))
    assert http.peak == 2


async def test_global_limit_enforced() -> None:
    http = SlowHttp()
    cached = CachedProbes(_bundle(http), Throttle(global_limit=3, per_host_limit=2))
    await asyncio.gather(*(cached.http.fetch(f"https://h{i}.example.com/") for i in range(10)))
    assert http.peak == 3


def test_throttle_rejects_bad_limits() -> None:
    with pytest.raises(ValueError):
        Throttle(0, 1)


async def test_cancelled_waiter_does_not_poison_shared_call() -> None:
    http = SlowHttp()
    cached = CachedProbes(_bundle(http), Throttle())
    first = asyncio.ensure_future(cached.http.fetch("https://a.example.com/"))
    await asyncio.sleep(0)
    first.cancel()
    info = await cached.http.fetch("https://a.example.com/")
    assert info.status == 200
    assert http.calls == 1
