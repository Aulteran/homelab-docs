"""Core data models shared by collectors, checks, the engine and reporters."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, computed_field, field_validator

MAX_MESSAGE_CHARS = 1000
MAX_VALUE_CHARS = 200

# C0/C1 controls (ESC, CSI, OSC introducers, ...), DEL, bidi overrides/isolates and
# line/paragraph separators. Anything the remote side controls must not reach a terminal.
_UNSAFE_CHARS = re.compile(
    "[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]"
)
_WHITESPACE_CONTROLS = re.compile("[\t\n\r\x0b\x0c]+")

_HOSTNAME_RE = re.compile(r"^(\*\.)?([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}$")


def sanitize_text(text: str, limit: int | None = None) -> str:
    """Strip terminal-hostile characters from ``text`` and cap its length.

    Remote-controlled strings (HTTP header values, NPM names, ...) end up in findings that
    are printed to terminals, so escape sequences, control characters and bidi overrides
    are removed at the source. Tabs and newlines become a single space.
    """
    text = _WHITESPACE_CONTROLS.sub(" ", text)
    text = _UNSAFE_CHARS.sub("", text)
    if limit is not None and len(text) > limit:
        text = text[: max(limit - 1, 0)] + "\u2026"
    return text


def is_valid_hostname(name: str) -> bool:
    """True for a lowercase DNS name (optionally ``*.`` wildcard), <= 253 chars, sane labels."""
    return len(name) <= 253 and _HOSTNAME_RE.fullmatch(name) is not None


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

    @field_validator("host", "key", mode="after")
    @classmethod
    def _clean_short(cls, v: str) -> str:
        return sanitize_text(v, MAX_VALUE_CHARS)

    @field_validator("message", mode="after")
    @classmethod
    def _clean_message(cls, v: str) -> str:
        return sanitize_text(v, MAX_MESSAGE_CHARS)

    @field_validator("evidence", mode="after")
    @classmethod
    def _clean_evidence(cls, v: dict[str, str]) -> dict[str, str]:
        return {
            sanitize_text(k, MAX_VALUE_CHARS): sanitize_text(val, MAX_VALUE_CHARS)
            for k, val in v.items()
        }

    @field_validator("baseline_reason", mode="after")
    @classmethod
    def _clean_reason(cls, v: str | None) -> str | None:
        return None if v is None else sanitize_text(v, MAX_MESSAGE_CHARS)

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

    @field_validator("detail", mode="after")
    @classmethod
    def _clean_detail(cls, v: str | None) -> str | None:
        return None if v is None else sanitize_text(v, MAX_MESSAGE_CHARS)


class ScanReport(BaseModel):
    tool_version: str
    started_at: datetime
    finished_at: datetime
    config_path: str
    hosts: list[str]
    checks_run: list[str]
    results: list[CheckResult]
    warnings: list[str] = Field(default_factory=list)

    @field_validator("warnings", mode="after")
    @classmethod
    def _clean_warnings(cls, v: list[str]) -> list[str]:
        return [sanitize_text(w, MAX_MESSAGE_CHARS) for w in v]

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


def mask_report_ips(report: ScanReport) -> ScanReport:
    """Copy of ``report`` with every IP literal replaced by a stable ``[ip-N]`` placeholder.

    Finding keys are masked too (and so are the fingerprints derived from them), which means
    masked reports can no longer be matched against an unmasked baseline by fingerprint.
    """
    from edgecheck.redact import IpMasker

    masker = IpMasker()

    def mask_finding(f: Finding) -> Finding:
        return f.model_copy(
            update={
                "key": masker.mask(f.key),
                "message": masker.mask(f.message),
                "evidence": {k: masker.mask(v) for k, v in f.evidence.items()},
                "remediation": masker.mask(f.remediation),
                "baseline_reason": None
                if f.baseline_reason is None
                else masker.mask(f.baseline_reason),
            }
        )

    results = [
        r.model_copy(
            update={
                "findings": [mask_finding(f) for f in r.findings],
                "detail": None if r.detail is None else masker.mask(r.detail),
            }
        )
        for r in report.results
    ]
    return report.model_copy(
        update={"results": results, "warnings": [masker.mask(w) for w in report.warnings]}
    )
