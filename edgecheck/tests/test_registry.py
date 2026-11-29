from __future__ import annotations

from collections.abc import Iterator

import pytest

from edgecheck.checks import REGISTRY, all_checks, register
from edgecheck.checks.base import BaseCheck, HostCheck, InventoryCheck, SkipCheck
from edgecheck.models import Finding, Host, Severity


@pytest.fixture
def clean_registry() -> Iterator[None]:
    before = dict(REGISTRY)
    yield
    REGISTRY.clear()
    REGISTRY.update(before)


def test_expected_checks_registered() -> None:
    assert {
        "ORIGIN_EXPOSED",
        "PRIVATE_IP_PUBLISHED",
        "NPM_SSL_NOT_FORCED",
        "NPM_NO_BLOCK_EXPLOITS",
        "NPM_NO_HSTS",
        "NPM_ADMIN_EXPOSED",
        "NPM_CERT_EXPIRY",
        "RISKY_PORT_OPEN",
    } <= set(REGISTRY)
    assert {c.id for c in all_checks() if c.opt_in} == {"RISKY_PORT_OPEN"}
    assert {c.id for c in all_checks() if c.needs_npm} == {
        "NPM_SSL_NOT_FORCED",
        "NPM_NO_BLOCK_EXPLOITS",
        "NPM_NO_HSTS",
        "NPM_ADMIN_EXPOSED",
        "NPM_CERT_EXPIRY",
    }


def test_all_checks_sorted_and_unique() -> None:
    ids = [c.id for c in all_checks()]
    assert ids == sorted(ids)
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("cls", all_checks(), ids=lambda c: c.id)
def test_metadata_complete(cls: type[BaseCheck]) -> None:
    assert cls.title.strip()
    assert cls.rationale.strip()
    assert cls.remediation.strip()
    assert isinstance(cls.severity, Severity)
    assert issubclass(cls, (HostCheck, InventoryCheck))


def test_register_rejects_duplicate(clean_registry: None) -> None:
    class Dup(HostCheck):
        id = "ORIGIN_EXPOSED"

        async def run(self, host: Host, ctx: object) -> list[Finding]:  # type: ignore[override]
            return []

    with pytest.raises(ValueError, match="duplicate"):
        register(Dup)


@pytest.mark.parametrize("bad", ["lower", "Mixed_Case", "TRAILING_", "_LEAD", "A__B", ""])
def test_register_rejects_bad_id(bad: str, clean_registry: None) -> None:
    class Bad(HostCheck):
        id = bad

        async def run(self, host: Host, ctx: object) -> list[Finding]:  # type: ignore[override]
            return []

    with pytest.raises(ValueError, match="UPPER_SNAKE"):
        register(Bad)


def test_register_rejects_missing_id(clean_registry: None) -> None:
    class NoId(HostCheck):
        async def run(self, host: Host, ctx: object) -> list[Finding]:  # type: ignore[override]
            return []

    with pytest.raises(ValueError, match="UPPER_SNAKE"):
        register(NoId)


def test_register_adds_and_returns_class(clean_registry: None) -> None:
    class Ok(HostCheck):
        id = "TEST_OK_1"
        title = "t"
        severity = Severity.LOW
        rationale = "r"
        remediation = "fix it"

        async def run(self, host: Host, ctx: object) -> list[Finding]:  # type: ignore[override]
            return []

    assert register(Ok) is Ok
    assert REGISTRY["TEST_OK_1"] is Ok
    f = Ok().finding("h.example.com", "msg", key="k", evidence={"a": "b"})
    assert (f.check_id, f.severity, f.title, f.remediation) == (
        "TEST_OK_1",
        Severity.LOW,
        "t",
        "fix it",
    )
    assert f.key == "k" and f.evidence == {"a": "b"}
    assert Ok().finding("h", "m", severity=Severity.HIGH).severity is Severity.HIGH


def test_skipcheck_carries_reason() -> None:
    exc = SkipCheck("does not resolve publicly")
    assert exc.reason == "does not resolve publicly"
    assert str(exc) == "does not resolve publicly"
