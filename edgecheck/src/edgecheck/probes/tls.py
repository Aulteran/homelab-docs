"""TLS handshake probe built on the standard library `ssl` module."""

from __future__ import annotations

import asyncio
import contextlib
import ssl
import warnings
from collections.abc import Callable
from datetime import UTC, datetime

from edgecheck.probes.base import TlsErrorKind, TlsInfo

VERIFY_EXPIRED = 10
VERIFY_HOSTNAME_MISMATCH = frozenset({62, 64})  # 62 = DNS name, 64 = IP address
# OpenSSL reasons that mean *our* side cannot speak the legacy protocol (not a server alert).
_LOCAL_UNSUPPORTED = ("NO_PROTOCOLS_AVAILABLE", "NO_CIPHERS_AVAILABLE", "NO_SUITABLE")


def _default_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _classify_verify(code: int) -> TlsErrorKind:
    if code == VERIFY_EXPIRED:
        return "expired"
    if code in VERIFY_HOSTNAME_MISMATCH:
        return "hostname_mismatch"
    return "untrusted"


class SslTlsProbe:
    """Inspect certificates (verifying them) and test legacy-protocol acceptance."""

    def __init__(
        self,
        timeout: float = 8.0,
        *,
        context_factory: Callable[[], ssl.SSLContext] = _default_context,
    ) -> None:
        self.timeout = timeout
        self._context_factory = context_factory

    async def inspect(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> TlsInfo:
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    address or hostname,
                    port,
                    ssl=self._context_factory(),
                    server_hostname=hostname,
                ),
                timeout=self.timeout,
            )
        except ssl.SSLCertVerificationError as exc:
            return TlsInfo(
                ok=False,
                error_kind=_classify_verify(exc.verify_code),
                error_code=exc.verify_code,
                error_message=exc.verify_message,
            )
        except ssl.SSLError as exc:
            return TlsInfo(
                ok=False, error_kind="handshake", error_message=exc.reason or "ssl error"
            )
        except TimeoutError:
            return TlsInfo(ok=False, error_kind="timeout", error_message="connection timed out")
        except OSError as exc:
            return TlsInfo(ok=False, error_kind="refused", error_message=type(exc).__name__)

        try:
            ssl_obj = writer.get_extra_info("ssl_object")
            cert = ssl_obj.getpeercert() if ssl_obj is not None else None
            protocol = ssl_obj.version() if ssl_obj is not None else None
        finally:
            writer.close()
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), timeout=self.timeout)
        not_after: datetime | None = None
        sans: tuple[str, ...] = ()
        if cert:
            raw = cert.get("notAfter")
            if isinstance(raw, str):
                not_after = datetime.fromtimestamp(ssl.cert_time_to_seconds(raw), tz=UTC)
            sans = tuple(value for _kind, value in cert.get("subjectAltName", ()))
        return TlsInfo(ok=True, protocol=protocol, not_after=not_after, sans=sans)

    async def accepts_legacy(
        self, hostname: str, port: int = 443, *, address: str | None = None
    ) -> bool | None:
        """True if the server completes a TLS 1.0/1.1 handshake; None if it cannot be tested.

        Certificate verification is disabled here ONLY: no application data is sent, the
        handshake is abandoned immediately, and nothing from the peer is trusted or used.
        """
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)  # legacy versions are the point
                ctx.minimum_version = ssl.TLSVersion.TLSv1
                ctx.maximum_version = ssl.TLSVersion.TLSv1_1
            ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        except (ssl.SSLError, ValueError):
            return None
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    address or hostname, port, ssl=ctx, server_hostname=hostname
                ),
                timeout=self.timeout,
            )
        except ssl.SSLError as exc:
            reason = exc.reason or ""
            if any(marker in reason for marker in _LOCAL_UNSUPPORTED):
                return None
            return False
        except (TimeoutError, OSError):
            return None
        writer.close()
        with contextlib.suppress(OSError, TimeoutError):
            await asyncio.wait_for(writer.wait_closed(), timeout=self.timeout)
        return True
