"""JSON reporter: the full ``ScanReport`` plus a ``summary`` block."""

from __future__ import annotations

import json
from typing import Any, ClassVar

from edgecheck.models import ScanReport


class JsonReporter:
    format: ClassVar[str] = "json"

    def render(self, report: ScanReport) -> str:
        data: dict[str, Any] = report.model_dump(mode="json")
        top = report.max_severity()
        data["summary"] = {
            "active": len(report.active_findings()),
            "counts": {sev.value: n for sev, n in report.counts().items()},
            "hosts": len(report.hosts),
            "max_severity": top.value if top is not None else None,
            "suppressed": len(report.suppressed_findings()),
        }
        return json.dumps(data, indent=2, sort_keys=True)


REPORTER = JsonReporter()
