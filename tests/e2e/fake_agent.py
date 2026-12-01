#!/usr/bin/env python3
"""Deterministic file editor used by the specter end-to-end tests.

This is not an AI agent. It performs fixed edits so the CLI workflow can be
tested without any model, network, or external service. It never calls the
specter CLI and never touches git.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

BRIEF = """\
# Brief: Add percentage discount

## Problem

The sample cart total has no way to apply a percentage discount.

## Goals

- Reduce a cart total by a whole-number percentage discount.

## Non-goals

- Coupon codes, tax, and currency conversion.

## Acceptance criteria

- Given a cart total of 10000 cents, when a 10 percent discount is applied,
  then the total is 9000 cents.

## Constraints

- Keep the pricing logic in `src/sample/price.py`.
- Standard library only.

## Risks

- Rounding half cents could surprise callers.
"""

DESIGN = """\
# Design: Add percentage discount

## Approach

Extend `total` with an optional `discount_percent` argument, validate its range,
and apply the discount with integer arithmetic.

## Interfaces

- `total(cents: int, discount_percent: int = 0) -> int`

## Data changes

None.

## Task breakdown

- T1: implement the discount calculation and its acceptance test.

## Test strategy

pytest unit tests in `tests/test_price.py`.

## Rollback

Revert `src/sample/price.py` and remove the discount test.
"""

TASKS: dict[str, Any] = {
    "schema_version": 1,
    "tasks": [
        {
            "id": "T1",
            "title": "Add discount calculation",
            "status": "todo",
            "depends_on": [],
            "acceptance": [
                "Given a cart total of 10000 cents, when a 10 percent discount "
                "is applied, then the total is 9000 cents."
            ],
        }
    ],
}

FAILING_TEST = """\
\"\"\"Acceptance test for the sample discount feature.\"\"\"

from __future__ import annotations

from sample.price import total


def test_percentage_discount_reduces_the_total() -> None:
    assert total(10_000, discount_percent=10) == 9_000
"""

IMPLEMENTATION = """\
\"\"\"Pricing helpers for the sample application.\"\"\"


def total(cents: int, discount_percent: int = 0) -> int:
    \"\"\"Return the cart total in cents after an optional percentage discount.\"\"\"

    if cents < 0:
        raise ValueError("cents must not be negative")
    if not 0 <= discount_percent <= 100:
        raise ValueError("discount_percent must be between 0 and 100")
    return (cents * (100 - discount_percent) + 50) // 100
"""


def feature_dir(project: Path, slug: str) -> Path:
    directory = project / ".specter/local" / "features" / slug
    if not directory.is_dir():
        raise SystemExit(f"feature does not exist: {directory}")
    return directory


def write_brief(project: Path, slug: str, *, blocker: bool = False) -> Path:
    path = feature_dir(project, slug) / "brief.md"
    path.write_text(BRIEF, encoding="utf-8")
    return path


def write_design(project: Path, slug: str, *, blocker: bool = False) -> Path:
    path = feature_dir(project, slug) / "design.md"
    path.write_text(DESIGN, encoding="utf-8")
    return path


def write_tasks(project: Path, slug: str, *, blocker: bool = False) -> Path:
    path = feature_dir(project, slug) / "tasks.json"
    path.write_text(json.dumps(TASKS, indent=2) + "\n", encoding="utf-8")
    return path


def write_failing_test(project: Path, slug: str, *, blocker: bool = False) -> Path:
    path = project / "tests" / "test_price.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FAILING_TEST, encoding="utf-8")
    return path


def implement(project: Path, slug: str, *, blocker: bool = False) -> Path:
    path = project / "src" / "sample" / "price.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(IMPLEMENTATION, encoding="utf-8")
    return path


def write_review(project: Path, slug: str, *, blocker: bool = False) -> Path:
    findings = [
        {
            "severity": "blocker" if blocker else "minor",
            "code": "AC_NOT_COVERED" if blocker else "NOTE",
            "message": (
                "Acceptance criterion 1 is not covered by a test."
                if blocker
                else "The acceptance test and implementation agree."
            ),
            "path": "tests/test_price.py",
            "line": 8,
        }
    ]
    payload = {
        "schema_version": 1,
        "feature": slug,
        "reviewer": "independent-reviewer",
        "findings": findings,
    }
    path = feature_dir(project, slug) / "review.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


COMMANDS = {
    "brief": write_brief,
    "design": write_design,
    "tasks": write_tasks,
    "failing-test": write_failing_test,
    "implementation": implement,
    "review": write_review,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("project", type=Path)
    parser.add_argument("slug")
    parser.add_argument(
        "--blocker",
        action="store_true",
        help="write a blocker finding instead of a minor note (review only)",
    )
    args = parser.parse_args(argv)
    project = args.project.resolve()
    if not project.is_dir():
        parser.error(f"project is not a directory: {project}")
    handler = COMMANDS[args.command]
    path = handler(project, args.slug, blocker=args.blocker)
    print(path.relative_to(project).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
