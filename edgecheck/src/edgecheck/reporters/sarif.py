"""SARIF 2.1.0 reporter (GitHub code scanning compatible)."""

from __future__ import annotations

import json
from typing import Any, ClassVar, Final

from edgecheck.checks import all_checks
from edgecheck.models import Finding, ScanReport, Severity

SARIF_SCHEMA: Final = "https://json.schemastore.org/sarif-2.1.0.json"
INFORMATION_URI: Final = "https://github.com/Aulteran/homelab-docs/tree/main/edgecheck"
FINGERPRINT_KEY: Final = "edgecheckFingerprint/v1"

SECURITY_SEVERITY: Final = {
    Severity.CRITICAL: "9.5",
    Severity.HIGH: "8.0",
    Severity.MEDIUM: "5.5",
    Severity.LOW: "3.0",
    Severity.INFO: "1.0",
}
LEVELS: Final = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "note",
}


def _rule(
    check_id: str, title: str, rationale: str, remediation: str, severity: Severity
) -> dict[str, Any]:
    return {
        "id": check_id,
        "name": check_id,
        "shortDescription": {"text": title},
        "fullDescription": {"text": rationale or title},
        "help": {
            "text": remediation or title,
            "markdown": f"**{title}**\n\n{remediation}" if remediation else title,
        },
        "defaultConfiguration": {"level": LEVELS[severity]},
        "properties": {"security-severity": SECURITY_SEVERITY[severity], "tags": ["security"]},
    }


def _rules(report: ScanReport) -> list[dict[str, Any]]:
    rules = {
        c.id: _rule(c.id, c.title, c.rationale, c.remediation, c.severity) for c in all_checks()
    }
    # Findings from checks outside the registry (e.g. plugins/tests) still need a rule entry.
    for r in report.results:
        for f in r.findings:
            rules.setdefault(
                f.check_id, _rule(f.check_id, f.title, f.message, f.remediation, f.severity)
            )
    return [rules[k] for k in sorted(rules)]


def _result(f: Finding, rule_index: dict[str, int], uri: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ruleId": f.check_id,
        "ruleIndex": rule_index[f.check_id],
        "level": LEVELS[f.severity],
        "message": {"text": f"[{f.host}] {f.message}"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": 1},
                },
                "logicalLocations": [{"name": f.host, "kind": "resource"}],
            }
        ],
        "partialFingerprints": {FINGERPRINT_KEY: f.fingerprint},
        "properties": {
            "security-severity": SECURITY_SEVERITY[f.severity],
            "severity": f.severity.value,
        },
    }
    if f.baselined:
        result["suppressions"] = [
            {"kind": "external", "justification": f.baseline_reason or "accepted risk"}
        ]
    return result


class SarifReporter:
    format: ClassVar[str] = "sarif"

    def render(self, report: ScanReport) -> str:
        rules = _rules(report)
        rule_index = {r["id"]: i for i, r in enumerate(rules)}
        findings = [*report.active_findings(), *report.suppressed_findings()]
        findings.sort(key=lambda f: (f.host, -f.severity.rank, f.check_id, f.key, f.baselined))
        doc: dict[str, Any] = {
            "$schema": SARIF_SCHEMA,
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "edgecheck",
                            "version": report.tool_version,
                            "informationUri": INFORMATION_URI,
                            "rules": rules,
                        }
                    },
                    "results": [_result(f, rule_index, report.config_path) for f in findings],
                }
            ],
        }
        return json.dumps(doc, indent=2, sort_keys=True)


REPORTER = SarifReporter()
