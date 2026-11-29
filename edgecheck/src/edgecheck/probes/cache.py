"""Politeness (throttling) and memoization wrappers around a `Probes` bundle."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Hashable
from contextlib import asynccontextmanager
from typing import Any, Literal

import httpx

from edgecheck.probes.base import HttpResponseInfo, Probes, TlsInfo


class Throttle:
    """Global and per-target concurrency limits: `async with throttle.slot(target)`.

    ``target`` should be the address actually being connected to (the IP) whenever it is known,
    so several hostnames that share one origin cannot multiply the load on it.
    """

    def __init__(self, global_limit: int = 8, per_host_limit: int = 2) -> None:
        if global_limit < 1 or per_host_limit < 1:
            raise ValueError("limits must be >= 1")
        self._global = asyncio.Semaphore(global_limit)
        self._per_host_limit = per_host_limit
        self._hosts: dict[str, asyncio.Semaphore] = {}

    @asynccontextmanager
    async def slot(self, host: str) -> AsyncIterator[None]:
        sem = self._hosts.setdefault(host, asyncio.Semaphore(self._per_host_limit))
        # Per-host first so waiters on a busy host do not hold global slots.
        async with sem, self._global:
            yield


class _Memo:
    """Share one task per key; identical concurrent and later calls reuse its outcome."""

    def __init__(self) -> None:
        self._tasks: dict[Hashable, asyncio.Task[Any]] = {}

    async def get(self, key: Hashable, factory: Callable[[], Awaitable[Any]]) -> Any:
        task = self._tasks.get(key)
        if task is None:

            async def runner() -> Any:
                return await factory()

            task = asyncio.ensure_future(runner())
            self._tasks[key] = task
        return await asyncio.shield(task)


class _CachedDns:
    def __init__(self, inner: Probes, throttle: Throttle, memo: _Memo) -> None:
        self._inner, self._throttle, self._memo = inner, throttle, memo

    async def resolve(self, name: str, rtype: Literal["A", "AAAA"]) -> list[str]:
        async def call() -> list[str]:
            async with self._throttle.slot(name):
                return await self._inner.dns.resolve(name, rtype)

        result: list[str] = await self._memo.get(("dns", name, rtype), call)
        return list(result)


class _CachedTls:
    def __init__(self, inner: Probes, throttle: Throttle, memo: _Memo) -> None:
        self._inner, self._throttle, self._memo = inner, throttle, memo

    async def inspect(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> TlsInfo:
        async def call() -> TlsInfo:
            async with self._throttle.slot(address or hostname):
                return await self._inner.tls.inspect(hostname, port, address=address)

        result: TlsInfo = await self._memo.get(("tls", hostname, port, address), call)
        return result

    async def accepts_legacy(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> bool | None:
        async def call() -> bool | None:
            async with self._throttle.slot(address or hostname):
                return await self._inner.tls.accepts_legacy(hostname, port, address=address)

        result: bool | None = await self._memo.get(("legacy", hostname, port, address), call)
        return result


class _CachedHttp:
    def __init__(self, inner: Probes, throttle: Throttle, memo: _Memo) -> None:
        self._inner, self._throttle, self._memo = inner, throttle, memo

    async def fetch(
        self, url: str, *, connect_ip: str | None = None, follow_redirects: bool = False
    ) -> HttpResponseInfo:
        host = _url_host(url)

        async def call() -> HttpResponseInfo:
            async with self._throttle.slot(connect_ip or host):
                return await self._inner.http.fetch(
                    url, connect_ip=connect_ip, follow_redirects=follow_redirects
                )

        result: HttpResponseInfo = await self._memo.get(
            ("http", url, connect_ip, follow_redirects), call
        )
        return result


class _CachedPorts:
    def __init__(self, inner: Probes, throttle: Throttle, memo: _Memo) -> None:
        self._inner, self._throttle, self._memo = inner, throttle, memo

    async def is_open(self, ip: str, port: int) -> bool:
        async def call() -> bool:
            async with self._throttle.slot(ip):
                return await self._inner.ports.is_open(ip, port)

        result: bool = await self._memo.get(("port", ip, port), call)
        return result


def _url_host(url: str) -> str:
    return httpx.URL(url).host.lower()


class CachedProbes(Probes):
    """A `Probes` bundle whose calls are throttled and memoized by their arguments.

    Concurrent identical calls share a single inner call (and its result or exception);
    there are no retries.
    """

    def __init__(self, inner: Probes, throttle: Throttle) -> None:
        memo = _Memo()
        super().__init__(
            dns=_CachedDns(inner, throttle, memo),
            tls=_CachedTls(inner, throttle, memo),
            http=_CachedHttp(inner, throttle, memo),
            ports=_CachedPorts(inner, throttle, memo),
        )
        self.inner = inner
        self.throttle = throttle
