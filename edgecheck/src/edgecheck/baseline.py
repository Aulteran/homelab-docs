"""Accepted-risk baseline (.edgecheck-baseline.yaml)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from edgecheck.config import ConfigError
from edgecheck.models import Finding
from edgecheck.redact import redact

TODO_REASON = "TODO: explain why this risk is accepted"


class BaselineEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check: str
    host: str  # glob
    key: str | None = None  # None matches every finding of the check on the host
    reason: str = Field(min_length=1)
    expires: date | None = None

    def matches(self, finding: Finding) -> bool:
        return (
            finding.check_id == self.check
            and fnmatchcase(finding.host.lower(), self.host.lower())
            and (self.key is None or self.key == finding.key)
        )

    def is_expired(self, today: date) -> bool:
        return self.expires is not None and self.expires < today

    def label(self) -> str:
        key = f" key={self.key}" if self.key is not None else ""
        return f"{self.check} on {self.host}{key}"


class Baseline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    accepted: list[BaselineEntry] = Field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> Baseline:
        """Load a baseline file. A missing file yields an empty baseline."""
        p = Path(path)
        try:
            text = p.read_text(encoding="utf-8")
        except FileNotFoundError:
            return cls()
        except OSError as exc:
            raise ConfigError(f"cannot read baseline {p}: {exc.strerror}") from exc
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ConfigError(redact(f"invalid YAML in baseline {p}: {exc}")) from exc
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ConfigError(f"baseline {p}: top level must be a mapping")
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            lines = [
                f"  {'.'.join(str(x) for x in e['loc'])}: {e['msg']}"
                for e in exc.errors(include_input=False, include_url=False)
            ]
            raise ConfigError(redact(f"invalid baseline {p}:\n" + "\n".join(lines))) from exc

    def apply(self, findings: Sequence[Finding], now: datetime) -> tuple[list[Finding], list[str]]:
        """Mark findings covered by a live entry as baselined; return (findings, warnings)."""
        today = now.date()
        warnings: list[str] = []
        live: list[BaselineEntry] = []
        for entry in self.accepted:
            if entry.is_expired(today):
                warnings.append(
                    f"baseline entry expired on {entry.expires}: {entry.label()} "
                    "(no longer suppressed)"
                )
                continue
            if entry.reason.strip().upper().startswith("TODO"):
                warnings.append(f"baseline entry has a TODO reason: {entry.label()}")
            live.append(entry)
        out: list[Finding] = []
        for finding in findings:
            match = next((e for e in live if e.matches(finding)), None)
            if match is None:
                out.append(finding)
            else:
                out.append(
                    finding.model_copy(update={"baselined": True, "baseline_reason": match.reason})
                )
        return out, warnings

    def merge_from(self, findings: Sequence[Finding], reason: str = TODO_REASON) -> int:
        """Add an entry for each finding not already covered; existing entries are kept.

        Returns the number of entries added.
        """
        added = 0
        for finding in sorted(findings, key=lambda f: (f.host, f.check_id, f.key)):
            if any(e.matches(finding) for e in self.accepted):
                continue
            self.accepted.append(
                BaselineEntry(
                    check=finding.check_id,
                    host=finding.host,
                    key=finding.key or None,
                    reason=reason,
                )
            )
            added += 1
        return added

    def dump(self) -> str:
        """Serialize to YAML (entries sorted for stable diffs)."""
        entries: list[dict[str, Any]] = []
        for e in sorted(self.accepted, key=lambda e: (e.host, e.check, e.key or "")):
            item: dict[str, Any] = {"check": e.check, "host": e.host}
            if e.key is not None:
                item["key"] = e.key
            item["reason"] = e.reason
            if e.expires is not None:
                item["expires"] = e.expires
            entries.append(item)
        return yaml.safe_dump(
            {"version": self.version, "accepted": entries}, sort_keys=False, allow_unicode=True
        )

    def write(self, path: str | Path) -> None:
        Path(path).write_text(self.dump(), encoding="utf-8")
