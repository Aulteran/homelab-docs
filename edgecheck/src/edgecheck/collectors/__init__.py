"""Inventory collectors: Cloudflare DNS, Nginx Proxy Manager and static config."""

from edgecheck.collectors.base import (
    Collector,
    CollectorError,
    CollectorOutput,
    build_collectors,
    make_api_client,
)

__all__ = [
    "Collector",
    "CollectorError",
    "CollectorOutput",
    "build_collectors",
    "make_api_client",
]
