"""Smoke tests for the command line entry points."""

from __future__ import annotations

import subprocess
import sys

import pytest

from specter import __version__
from specter.cli import main


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == f"specter {__version__}"


def test_module_entry_point_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "specter", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"specter {__version__}"


def test_no_command_is_usage_error() -> None:
    assert main([]) == 2


def test_unknown_command_is_usage_error() -> None:
    assert main(["frobnicate"]) == 2


def test_usage_error_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "example", "--json"]) == 2
    captured = capsys.readouterr()
    assert '"ok": false' in captured.out
    assert '"code": "usage"' in captured.out
