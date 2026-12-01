"""Shared helpers for the specter test suite.

Tests use the real CLI through ``python -m specter`` so exit codes, JSON output,
and process boundaries are exercised. Helpers only create projects below
temporary directories.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
DEFAULT_TEST_COMMAND = [sys.executable, "-c", "print('tests passed')"]
DEFAULT_LINT_COMMAND = [sys.executable, "-c", "print('lint passed')"]
RED_COMMAND = [sys.executable, "-c", "import sys; sys.exit(1)"]
GREEN_COMMAND = [sys.executable, "-c", "print('green')"]


def cli_env() -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SRC_DIR) + (os.pathsep + existing if existing else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("SPECTER_DEBUG", None)
    env.pop("DELIVER_DEBUG", None)
    return env


def run_cli(
    cwd: Path,
    *args: object,
    timeout: float = 120,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = cli_env()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "specter", *(str(arg) for arg in args)],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def run_cli_bytes(
    cwd: Path, *args: object, timeout: float = 120
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "specter", *(str(arg) for arg in args)],
        cwd=str(cwd),
        env=cli_env(),
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def assert_ok(result: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]:
    assert result.returncode == 0, (
        f"expected success, got {result.returncode}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    return result


def assert_code(
    result: subprocess.CompletedProcess[str], expected: int
) -> subprocess.CompletedProcess[str]:
    assert result.returncode == expected, (
        f"expected exit {expected}, got {result.returncode}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    return result


def json_stdout(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - failure detail
        raise AssertionError(
            f"stdout was not JSON: {exc}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        ) from exc
    assert isinstance(payload, dict)
    return payload


def init_project(root: Path, name: str = "sample") -> dict[str, Any]:
    result = assert_code(run_cli(root, "init", "--name", name, "--json"), 0)
    return json_stdout(result)


VALID_BRIEF = """# Brief: Discount feature

## Problem
Checkout has no way to apply a percentage discount.

## Goals
- Apply a percentage discount to a cart total.

## Non-goals
- Coupon codes.

## Acceptance criteria
- Given a cart total of 100, when a 10 percent discount is applied, then the total is 90.

## Constraints
- Standard library only.

## Risks
- Rounding errors.
"""

VALID_DESIGN = """# Design: Discount feature

## Approach
Add a discount parameter to the pricing function and test it directly.

## Interfaces
- `total(cents: int, discount_percent: int = 0) -> int`

## Data changes
None.

## Task breakdown
- T1: implement the discount calculation and its tests.

## Test strategy
pytest unit tests in `tests/test_price.py`.

## Rollback
Revert the commit that changes `price.py`.
"""


def write_brief(
    root: Path, slug: str, *, text: str | None = None, title: str = "Discount feature"
) -> Path:
    path = root / ".specter/local" / "features" / slug / "brief.md"
    path.write_text(text if text is not None else VALID_BRIEF, encoding="utf-8")
    return path


def write_design(root: Path, slug: str, *, text: str | None = None) -> Path:
    path = root / ".specter/local" / "features" / slug / "design.md"
    path.write_text(text if text is not None else VALID_DESIGN, encoding="utf-8")
    return path


def write_tasks(
    root: Path,
    slug: str,
    tasks: list[dict[str, Any]] | None = None,
) -> Path:
    payload = {
        "schema_version": 1,
        "tasks": tasks
        if tasks is not None
        else [
            {
                "id": "T1",
                "title": "Add discount calculation",
                "status": "todo",
                "depends_on": [],
                "acceptance": [
                    "Given a cart total, when a discount is applied, then the total is reduced."
                ],
            }
        ],
    }
    path = root / ".specter/local" / "features" / slug / "tasks.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def set_commands(
    root: Path,
    test_command: list[str] | None = None,
    lint_command: list[str] | None = None,
    *,
    timeout_seconds: int | None = None,
    max_output_bytes: int | None = None,
) -> None:
    path = root / ".specter/local" / "config.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["commands"]["test"] = test_command if test_command is not None else DEFAULT_TEST_COMMAND
    data["commands"]["lint"] = lint_command if lint_command is not None else DEFAULT_LINT_COMMAND
    if timeout_seconds is not None:
        data.setdefault("limits", {})["command_timeout_seconds"] = timeout_seconds
    if max_output_bytes is not None:
        data.setdefault("limits", {})["max_output_bytes"] = max_output_bytes
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def new_feature(root: Path, slug: str = "add-discount", *, title: str = "Discount feature") -> None:
    assert_ok(run_cli(root, "new", slug, "--title", title))


def prepare_planned(root: Path, slug: str = "add-discount") -> None:
    init_project(root)
    new_feature(root, slug)
    write_brief(root, slug)
    write_design(root, slug)
    write_tasks(root, slug)
    assert_ok(run_cli(root, "check", "brief", slug))
    assert_ok(run_cli(root, "check", "plan", slug))


def prepare_approved(root: Path, slug: str = "add-discount") -> None:
    prepare_planned(root, slug)
    assert_ok(run_cli(root, "approve", slug, "--gate", "design", "--by", "kai"))
    assert_ok(run_cli(root, "approve", slug, "--gate", "build", "--by", "kai"))


def prepare_building(root: Path, slug: str = "add-discount") -> None:
    prepare_approved(root, slug)
    assert_ok(run_cli(root, "build", "start", slug, "--by", "kai"))


def record_red(root: Path, slug: str = "add-discount") -> None:
    assert_ok(
        run_cli(
            root,
            "run",
            slug,
            "--kind",
            "test",
            "--expect",
            "fail",
            "--",
            *RED_COMMAND,
        )
    )


def record_green(root: Path, slug: str = "add-discount") -> None:
    assert_ok(
        run_cli(
            root,
            "run",
            slug,
            "--kind",
            "test",
            "--expect",
            "pass",
            "--",
            *GREEN_COMMAND,
        )
    )


def write_review(
    root: Path,
    slug: str = "add-discount",
    findings: list[dict[str, Any]] | None = None,
) -> Path:
    payload = {
        "schema_version": 1,
        "feature": slug,
        "reviewer": "independent-reviewer",
        "findings": findings if findings is not None else [],
    }
    path = root / ".specter/local" / "features" / slug / "review.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def prepare_built(root: Path, slug: str = "add-discount", *, task_id: str = "T1") -> None:
    prepare_building(root, slug)
    set_commands(root)
    record_red(root, slug)
    record_green(root, slug)
    assert_ok(run_cli(root, "task", "set", slug, task_id, "--status", "done"))
