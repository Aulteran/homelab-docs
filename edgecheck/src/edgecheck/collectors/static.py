"""Static collector: records declared in edgecheck.yaml."""

from __future__ import annotations

from typing import TYPE_CHECKING

from edgecheck.collectors.base import KEPT_RECORD_TYPES, CollectorOutput, normalize_name
from edgecheck.models import DnsRecord

if TYPE_CHECKING:
    from edgecheck.config import EdgecheckConfig


class StaticCollector:
    name = "static"

    def __init__(self, cfg: EdgecheckConfig) -> None:
        self._cfg = cfg

    async def collect(self) -> CollectorOutput:
        out = CollectorOutput()
        for host in self._cfg.sources.static.hosts:
            name = normalize_name(host.name)
            for rec in host.records:
                rtype = rec.type.strip().upper()
                if rtype not in KEPT_RECORD_TYPES:
                    out.warnings.append(f"static: ignoring unsupported record type {rec.type!r}")
                    continue
                content = rec.content.strip()
                if rtype == "CNAME":
                    content = normalize_name(content)
                out.records.append(
                    DnsRecord(
                        name=name,
                        type=rtype,
                        content=content,
                        proxied=rec.proxied,
                        source="static",
                    )
                )
        return out
