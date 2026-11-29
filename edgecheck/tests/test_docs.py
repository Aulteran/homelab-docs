"""Keeps the documentation in step with the code: generated checks reference and README coverage."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from edgecheck.checks import all_checks
from edgecheck.cli import app

ROOT = Path(__file__).resolve().parents[1]


def test_checks_markdown_matches_generated_output() -> None:
    result = CliRunner().invoke(app, ["checks", "--format", "markdown"])
    assert result.exit_code == 0
    committed = (ROOT / "docs" / "checks.md").read_text(encoding="utf-8")
    assert committed == result.output, (
        "docs/checks.md is stale; regenerate with: "
        "edgecheck checks --format markdown > docs/checks.md"
    )


def test_readme_mentions_every_registered_check() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    missing = sorted(cls.id for cls in all_checks() if f"`{cls.id}`" not in readme)
    assert not missing, f"README.md does not mention: {', '.join(missing)}"
