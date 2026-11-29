"""Shared fixtures and helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from edgecheck.config import EdgecheckConfig
from edgecheck.ipranges import CloudflareRanges
from edgecheck.models import DnsRecord, Host, Inventory
from edgecheck.probes.base import Probes
from tests.fakes import FakeHttpProbe, FakePortProbe, FakeResolver, FakeTlsProbe

if TYPE_CHECKING:
    from edgecheck.checks.base import CheckContext  # added in phase 6

FIXED_NOW = datetime(2026, 1, 15, tzinfo=UTC)


def make_host(
    name: str = "app.example.com",
    *,
    records: list[DnsRecord] | None = None,
    expect_proxied: bool | None = None,
    **kwargs: Any,
) -> Host:
    return Host(
        name=name,
        records=records or [],
        expect_proxied=expect_proxied,
        sources={r.source for r in records or []},
        **kwargs,
    )


def make_config(**overrides: Any) -> EdgecheckConfig:
    data: dict[str, Any] = {"domains": ["example.com"], **overrides}
    return EdgecheckConfig.model_validate(data)


def make_fake_probes(
    *,
    dns: FakeResolver | None = None,
    tls: FakeTlsProbe | None = None,
    http: FakeHttpProbe | None = None,
    ports: FakePortProbe | None = None,
) -> Probes:
    return Probes(
        dns=dns or FakeResolver(),
        tls=tls or FakeTlsProbe(),
        http=http or FakeHttpProbe(),
        ports=ports or FakePortProbe(),
    )


def make_ctx(
    hosts: list[Host] | None = None,
    *,
    probes: Probes | None = None,
    config: EdgecheckConfig | None = None,
    probe_enabled: bool = True,
) -> CheckContext:
    # Imported lazily: CheckContext lands in phase 6.
    from edgecheck.checks.base import CheckContext

    inventory = Inventory(hosts={h.name: h for h in hosts or []})
    return CheckContext(
        config=config or make_config(),
        probes=probes or make_fake_probes(),
        cf=CloudflareRanges.bundled(),
        now=FIXED_NOW,
        probe_enabled=probe_enabled,
        inventory=inventory,
    )


@pytest.fixture
def fake_probes() -> Probes:
    return make_fake_probes()
