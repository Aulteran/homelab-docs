"""Markdown reporter, safe for ``$GITHUB_STEP_SUMMARY``.

Every piece of scan-derived text (hostnames, header values, messages, reasons) is attacker
influenced, so it passes through :func:`md_escape` before it lands in a table cell or heading.
"""

from __future__ import annotations

import re
from itertools import groupby
from typing import ClassVar

from edgecheck.models import CheckResult, Finding, ScanReport, Severity

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_SPECIALS = re.compile(r"([\\`*_\[\]|~])")


def md_escape(text: str) -> str:
    """Make ``text`` inert in a single-line Markdown context (table cell, heading, bullet).

    HTML metacharacters become entities (so ``<script>`` renders as literal text), Markdown
    punctuation and the table delimiter ``|`` are backslash-escaped, and any run of newlines or
    other control characters collapses to a single space so a value can never start a new row.
    """
    text = _CONTROL.sub(" ", text)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _SPECIALS.sub(r"\\\1", text)


def _row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |"


def _sev(sev: Severity) -> str:
    return sev.value.upper()


class MarkdownReporter:
    format: ClassVar[str] = "markdown"

    def render(self, report: ScanReport) -> str:
        lines: list[str] = ["# edgecheck report", ""]
        lines += self._summary(report)
        if report.warnings:
            lines += ["## Warnings", ""]
            lines += [f"- {md_escape(w)}" for w in report.warnings]
            lines.append("")

        active = report.active_findings()
        lines += ["## Findings", ""]
        if not active:
            lines += ["No active findings.", ""]
        for host, group in groupby(active, key=lambda f: f.host):
            lines += [f"### {md_escape(host)}", ""]
            lines += [_row("Severity", "Check", "Finding", "Remediation")]
            lines += [_row("---", "---", "---", "---")]
            for f in group:
                lines.append(
                    _row(
                        _sev(f.severity),
                        md_escape(f.check_id),
                        md_escape(f.message),
                        md_escape(f.remediation),
                    )
                )
            lines.append("")

        suppressed = report.suppressed_findings()
        if suppressed:
            lines += ["## Suppressed (accepted risk)", ""]
            lines += [_row("Host", "Severity", "Check", "Finding", "Reason"), _row(*["---"] * 5)]
            for f in suppressed:
                lines.append(_suppressed_row(f))
            lines.append("")

        problems = [r for r in report.results if r.status in ("error", "skipped")]
        if problems:
            lines += ["## Errors and skipped checks", ""]
            lines += [_row("Status", "Check", "Host", "Detail"), _row(*["---"] * 4)]
            for r in sorted(problems, key=lambda r: (r.status, r.check_id, r.host)):
                lines.append(_problem_row(r))
            lines.append("")

        return "\n".join(lines).rstrip("\n")

    @staticmethod
    def _summary(report: ScanReport) -> list[str]:
        counts = report.counts()
        lines = [_row("Severity", "Active findings"), _row("---", "---:")]
        for sev in sorted(Severity, key=lambda s: -s.rank):
            lines.append(_row(_sev(sev), str(counts[sev])))
        lines += [
            "",
            f"- Hosts scanned: {len(report.hosts)}",
            f"- Checks run: {len(report.checks_run)}",
            f"- Suppressed findings: {len(report.suppressed_findings())}",
            f"- Config: {md_escape(report.config_path)}",
            f"- Started: {report.started_at.isoformat()}",
            f"- edgecheck version: {md_escape(report.tool_version)}",
            "",
        ]
        return lines


def _suppressed_row(f: Finding) -> str:
    return _row(
        md_escape(f.host),
        _sev(f.severity),
        md_escape(f.check_id),
        md_escape(f.message),
        md_escape(f.baseline_reason or ""),
    )


def _problem_row(r: CheckResult) -> str:
    return _row(r.status, md_escape(r.check_id), md_escape(r.host), md_escape(r.detail or ""))


REPORTER = MarkdownReporter()
