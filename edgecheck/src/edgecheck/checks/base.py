"""Check framework: context, base classes and the check registry.

Checks only see probe *interfaces* (``ctx.probes``); they must never import httpx, ssl,
socket or dns directly.
"""

from __future__ import annotations

import asyncio
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from edgecheck.config import EdgecheckConfig
from edgecheck.ipranges import CloudflareRanges
from edgecheck.models import Finding, Host, Inventory, Severity
from edgecheck.probes.base import Probes

_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")


class SkipCheck(Exception):
    """Raised by a check that cannot run; the engine records ``status="skipped"``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class CheckContext:
    config: EdgecheckConfig
    probes: Probes
    cf: CloudflareRanges
    now: datetime
    probe_enabled: bool  # False under --no-probe
    inventory: Inventory
    _public_ips: dict[str, list[str]] = field(default_factory=dict, init=False, repr=False)

    async def public_ips(self, host: Host) -> list[str]:
        """Public A (first) then AAAA addresses for ``host``; memoized per host name.

        Callers must gate on ``probe_enabled`` themselves. ``ProbeError`` propagates.
        """
        cached = self._public_ips.get(host.name)
        if cached is not None:
            return list(cached)
        v4, v6 = await asyncio.gather(
            self.probes.dns.resolve(host.name, "A"),
            self.probes.dns.resolve(host.name, "AAAA"),
        )
        ips = list(dict.fromkeys([*v4, *v6]))
        self._public_ips[host.name] = ips
        return list(ips)


class BaseCheck(ABC):
    id: ClassVar[str]
    title: ClassVar[str]
    severity: ClassVar[Severity]  # default severity
    rationale: ClassVar[str]
    remediation: ClassVar[str]
    needs_probe: ClassVar[bool] = False
    needs_npm: ClassVar[bool] = False
    opt_in: ClassVar[bool] = False

    def finding(
        self,
        host: str,
        message: str,
        *,
        key: str = "",
        severity: Severity | None = None,
        evidence: dict[str, str] | None = None,
    ) -> Finding:
        return Finding(
            check_id=self.id,
            host=host,
            severity=severity or self.severity,
            title=self.title,
            message=message,
            key=key,
            evidence=dict(evidence or {}),
            remediation=self.remediation,
        )


class HostCheck(BaseCheck):
    @abstractmethod
    async def run(self, host: Host, ctx: CheckContext) -> list[Finding]: ...


class InventoryCheck(BaseCheck):
    @abstractmethod
    async def run_inventory(self, ctx: CheckContext) -> list[Finding]: ...


REGISTRY: dict[str, type[BaseCheck]] = {}


def register[C: type[BaseCheck]](cls: C) -> C:
    """Class decorator adding a check to ``REGISTRY``. Ids are unique UPPER_SNAKE."""
    check_id = getattr(cls, "id", None)
    if not isinstance(check_id, str) or not _ID_RE.match(check_id):
        raise ValueError(f"{cls.__name__}: check id must be UPPER_SNAKE, got {check_id!r}")
    if check_id in REGISTRY:
        raise ValueError(f"duplicate check id {check_id}")
    REGISTRY[check_id] = cls
    return cls


def all_checks() -> list[type[BaseCheck]]:
    """Every registered check class, sorted by id."""
    return [REGISTRY[k] for k in sorted(REGISTRY)]
