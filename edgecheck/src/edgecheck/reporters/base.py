"""Reporter protocol and registry for machine-readable output formats."""

from __future__ import annotations

from importlib import import_module
from typing import ClassVar, Final, Protocol

from edgecheck.models import ScanReport

# format name -> module that defines a module-level ``REPORTER`` object (a `Reporter`).
# Adding a format means adding a module; the table format is rendered by `render_terminal`.
REPORTER_MODULES: Final = {
    "json": "edgecheck.reporters.jsonfmt",
    "markdown": "edgecheck.reporters.markdown",
    "html": "edgecheck.reporters.html",
    "sarif": "edgecheck.reporters.sarif",
}
FORMATS: Final = ("table", *REPORTER_MODULES)


class Reporter(Protocol):
    format: ClassVar[str]

    def render(self, report: ScanReport) -> str:
        """Pure, deterministic rendering of a report."""
        ...


def get_reporter(fmt: str) -> Reporter:
    """Return the reporter for ``fmt``; NotImplementedError if its module does not exist yet."""
    module_name = REPORTER_MODULES.get(fmt)
    if module_name is None:
        raise ValueError(f"unknown format {fmt!r}")
    try:
        module = import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        raise NotImplementedError(f"output format {fmt!r} is not implemented yet") from None
    reporter: Reporter = module.REPORTER
    return reporter
