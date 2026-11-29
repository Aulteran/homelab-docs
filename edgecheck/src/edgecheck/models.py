"""Core data models shared by collectors, checks, the engine and reporters."""

from __future__ import annotations

import hashlib
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, computed_field


class Severity(StrEnum):
    """Finding severity, ordered from INFO (lowest) to CRITICAL (highest)."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _SEVERITY_ORDER.index(self)

    @classmethod
    def parse(cls, s: str) -> Severity:
        try:
            return cls(s.strip().lower())
        except ValueError:
            valid = ", ".join(m.value for m in cls)
            raise ValueError(f"unknown severity {s!r} (expected one of: {valid})") from None


_SEVERITY_ORDER = [
    Severity.INFO,
    Severity.LOW,
    Severity.MEDIUM,
    Severity.HIGH,
    Severity.CRITICAL,
]

FailOn = Severity | Literal["never"]


class DnsRecord(BaseModel, frozen=True):
    name: str
    type: str
    content: str
    proxied: bool | None = None  # None = unknown (static source)
    zone: str | None = None
    source: str  # "cloudflare" | "static"


class ProxyHost(BaseModel):
    """Normalized Nginx Proxy Manager proxy host."""

    id: int
    domain_names: list[str]
    forward_scheme: str
    forward_host: str
    forward_port: int
    enabled: bool = True
    ssl_forced: bool = False
    hsts_enabled: bool = False
    block_exploits: bool = False
    http2_support: bool = False
    access_list_id: int = 0
    certificate_id: int = 0
    cert_expires: datetime | None = None
    cert_name: str | None = None


class Host(BaseModel):
    name: str
    zone: str | None = None
    records: list[DnsRecord] = Field(default_factory=list)
    proxy_hosts: list[ProxyHost] = Field(default_factory=list)
    sources: set[str] = Field(default_factory=set)
    expect_proxied: bool | None = None

    @property
    def is_wildcard(self) -> bool:
        return self.name.startswith("*.")

    @property
    def probeable(self) -> bool:
        return not self.is_wildcard and not any(
            label.startswith("_") for label in self.name.split(".")
        )

    @property
    def proxied(self) -> bool:
        return any(r.proxied is True for r in self.records) or bool(self.expect_proxied)


class Inventory(BaseModel):
    hosts: dict[str, Host] = Field(default_factory=dict)

    def sorted_hosts(self) -> list[Host]:
        return [self.hosts[name] for name in sorted(self.hosts)]


class Finding(BaseModel, frozen=True):
    check_id: str
    host: str
    severity: Severity
    title: str
    message: str
    key: str = ""  # stable discriminator (IP, header, port)
    evidence: dict[str, str] = Field(default_factory=dict)
    remediation: str = ""
    baselined: bool = False
    baseline_reason: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def fingerprint(self) -> str:
        raw = f"{self.check_id}|{self.host}|{self.key}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


class CheckResult(BaseModel):
    check_id: str
    host: str  # "*" for inventory-scope checks
    status: Literal["pass", "fail", "error", "skipped"]
    findings: list[Finding] = Field(default_factory=list)
    detail: str | None = None


class ScanReport(BaseModel):
    tool_version: str
    started_at: datetime
    finished_at: datetime
    config_path: str
    hosts: list[str]
    checks_run: list[str]
    results: list[CheckResult]
    warnings: list[str] = Field(default_factory=list)

    def _all_findings(self) -> list[Finding]:
        return [f for r in self.results for f in r.findings]

    def active_findings(self) -> list[Finding]:
        found = [f for f in self._all_findings() if not f.baselined]
        return sorted(found, key=lambda f: (f.host, -f.severity.rank, f.check_id, f.key))

    def suppressed_findings(self) -> list[Finding]:
        found = [f for f in self._all_findings() if f.baselined]
        return sorted(found, key=lambda f: (f.host, -f.severity.rank, f.check_id, f.key))

    def counts(self) -> dict[Severity, int]:
        counts = {sev: 0 for sev in Severity}
        for f in self.active_findings():
            counts[f.severity] += 1
        return counts

    def max_severity(self) -> Severity | None:
        active = self.active_findings()
        if not active:
            return None
        return max((f.severity for f in active), key=lambda s: s.rank)

    def exit_code(self, fail_on: FailOn) -> int:
        if fail_on == "never":
            return 0
        top = self.max_severity()
        return 1 if top is not None and top.rank >= fail_on.rank else 0
