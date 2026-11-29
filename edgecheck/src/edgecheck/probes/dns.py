"""DNS resolver probe backed by dnspython."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

import dns.asyncresolver
import dns.exception
import dns.resolver

from edgecheck.probes.base import ProbeError


class DnspythonResolver:
    """Resolve A/AAAA records. `nameservers=None` uses the system resolver configuration."""

    def __init__(self, nameservers: Sequence[str] | None = None, timeout: float = 8.0) -> None:
        self.resolver = dns.asyncresolver.Resolver(configure=nameservers is None)
        if nameservers is not None:
            self.resolver.nameservers = list(nameservers)
        self.resolver.timeout = timeout
        self.resolver.lifetime = timeout

    @classmethod
    def from_config(cls, resolvers: Sequence[str], timeout: float = 8.0) -> DnspythonResolver:
        """Build from `scan.resolvers`; the single entry "system" selects system DNS."""
        if not resolvers or list(resolvers) == ["system"]:
            return cls(None, timeout)
        return cls([r for r in resolvers if r != "system"], timeout)

    async def resolve(self, name: str, rtype: Literal["A", "AAAA"]) -> list[str]:
        try:
            answer = await self.resolver.resolve(name, rtype)
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.YXDOMAIN):
            return []
        except dns.exception.Timeout as exc:
            raise ProbeError(f"DNS timeout resolving {rtype} for {name}") from exc
        except dns.resolver.NoNameservers as exc:
            raise ProbeError(f"DNS servers failed resolving {rtype} for {name}") from exc
        except dns.exception.DNSException as exc:
            raise ProbeError(
                f"DNS error resolving {rtype} for {name}: {type(exc).__name__}"
            ) from exc
        return sorted({rdata.to_text() for rdata in answer})
