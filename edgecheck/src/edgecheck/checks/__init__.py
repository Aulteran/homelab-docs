"""Security checks. Importing this package registers every check module."""

from __future__ import annotations

from edgecheck.checks import base as base
from edgecheck.checks import dns as dns
from edgecheck.checks import http as http
from edgecheck.checks import npm as npm
from edgecheck.checks import ports as ports
from edgecheck.checks import tls as tls
from edgecheck.checks.base import (
    REGISTRY,
    BaseCheck,
    CheckContext,
    HostCheck,
    InventoryCheck,
    SkipCheck,
    all_checks,
    register,
)

__all__ = [
    "REGISTRY",
    "BaseCheck",
    "CheckContext",
    "HostCheck",
    "InventoryCheck",
    "SkipCheck",
    "all_checks",
    "register",
]
