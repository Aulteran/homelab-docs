"""Tests for the version command and the python -m entry point."""

import runpy
import sys

import pytest
from typer.testing import CliRunner

from edgecheck.cli import app


def test_version_command_prints_version() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == "edgecheck 0.1.0"


def test_python_m_entry_point_prints_version(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["edgecheck", "version"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module("edgecheck", run_name="__main__")
    assert exc_info.value.code == 0
    assert capsys.readouterr().out.strip() == "edgecheck 0.1.0"
