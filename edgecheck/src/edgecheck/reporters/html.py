"""Self-contained HTML reporter (Jinja2 template, autoescape on, no external resources)."""

from __future__ import annotations

from itertools import groupby
from typing import Any, ClassVar

from jinja2 import Environment, PackageLoader

from edgecheck.models import ScanReport, Severity

TEMPLATE_NAME = "report.html.j2"

# autoescape=True (not select_autoescape): the template extension is ".j2", which the
# extension-based helper would not match, silently disabling escaping.
_ENV = Environment(
    loader=PackageLoader("edgecheck", "templates"),
    autoescape=True,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)


class HtmlReporter:
    format: ClassVar[str] = "html"

    def render(self, report: ScanReport) -> str:
        counts = report.counts()
        hosts = [
            {"name": host, "findings": list(group)}
            for host, group in groupby(report.active_findings(), key=lambda f: f.host)
        ]
        problems = sorted(
            (r for r in report.results if r.status in ("error", "skipped")),
            key=lambda r: (r.status, r.check_id, r.host),
        )
        context: dict[str, Any] = {
            "report": report,
            "severities": sorted(Severity, key=lambda s: -s.rank),
            "counts": counts,
            "hosts": hosts,
            "suppressed": report.suppressed_findings(),
            "problems": problems,
        }
        return _ENV.get_template(TEMPLATE_NAME).render(context)


REPORTER = HtmlReporter()
