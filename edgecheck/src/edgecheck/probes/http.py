"""HTTP probe built on httpx. TLS verification stays on."""

from __future__ import annotations

import ssl
from urllib.parse import urljoin

import httpx

from edgecheck import __version__
from edgecheck.probes.base import HttpResponseInfo

SNIPPET_BYTES = 4096
MAX_REDIRECTS = 3
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def make_http_client(timeout: float = 8.0) -> httpx.AsyncClient:
    """Client for probing: verify=True, no automatic redirects, identifying User-Agent."""
    return httpx.AsyncClient(
        verify=True,
        timeout=timeout,
        follow_redirects=False,
        headers={"User-Agent": f"edgecheck/{__version__}"},
    )


def _is_tls_error(exc: BaseException | None) -> bool:
    seen = 0
    while exc is not None and seen < 8:
        if isinstance(exc, ssl.SSLError):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


class HttpxProbe:
    def __init__(self, client: httpx.AsyncClient, *, max_redirects: int = MAX_REDIRECTS) -> None:
        self._client = client
        self._max_redirects = max_redirects

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    async def fetch(
        self, url: str, *, connect_ip: str | None = None, follow_redirects: bool = False
    ) -> HttpResponseInfo:
        current = url
        hops = 0
        while True:
            info = await self._fetch_once(current, connect_ip)
            if (
                not follow_redirects
                or info.error is not None
                or info.status not in _REDIRECT_STATUSES
                or not info.location
                or hops >= self._max_redirects
            ):
                return info
            target = urljoin(current, info.location)
            if httpx.URL(target).host.lower() != httpx.URL(current).host.lower():
                return info  # never follow off-host: targets come only from our own inventory
            current = target
            hops += 1

    async def _fetch_once(self, url: str, connect_ip: str | None) -> HttpResponseInfo:
        parsed = httpx.URL(url)
        headers: dict[str, str] = {}
        extensions: dict[str, object] = {}
        request_url = parsed
        if connect_ip is not None:
            default_port = 443 if parsed.scheme == "https" else 80
            headers["Host"] = (
                parsed.host
                if parsed.port in (None, default_port)
                else f"{parsed.host}:{parsed.port}"
            )
            extensions["sni_hostname"] = parsed.host
            request_url = parsed.copy_with(host=connect_ip)
        request = self._client.build_request(
            "GET", request_url, headers=headers, extensions=extensions
        )
        try:
            response = await self._client.send(request, stream=True, follow_redirects=False)
        except httpx.TimeoutException:
            return HttpResponseInfo(url=url, status=None, headers={}, error="timeout")
        except httpx.ConnectError as exc:
            kind = "tls" if _is_tls_error(exc) else "refused"
            return HttpResponseInfo(url=url, status=None, headers={}, error=kind)
        except httpx.HTTPError as exc:
            if _is_tls_error(exc):
                return HttpResponseInfo(url=url, status=None, headers={}, error="tls")
            return HttpResponseInfo(url=url, status=None, headers={}, error=type(exc).__name__)
        try:
            chunks: list[bytes] = []
            size = 0
            try:
                async for chunk in response.aiter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= SNIPPET_BYTES:
                        break
            except httpx.HTTPError:
                pass  # headers are valid; keep whatever body we got
            headers_out: dict[str, str] = {}
            for key, value in response.headers.multi_items():
                lk = key.lower()
                headers_out[lk] = f"{headers_out[lk]}, {value}" if lk in headers_out else value
            snippet = b"".join(chunks)[:SNIPPET_BYTES].decode("utf-8", errors="replace")
            return HttpResponseInfo(
                url=url,
                status=response.status_code,
                headers=headers_out,
                location=headers_out.get("location"),
                body_snippet=snippet,
            )
        finally:
            await response.aclose()
