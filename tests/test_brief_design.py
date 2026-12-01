"""Brief and design validation, and the check commands' stage effects."""

from __future__ import annotations

from pathlib import Path

import pytest

from specter.brief import brief_issues
from specter.design import design_issues
from tests.support import (
    VALID_BRIEF,
    VALID_DESIGN,
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    prepare_planned,
    run_cli,
    write_brief,
    write_design,
)

REQUIRED_BRIEF_HEADINGS = (
    "Problem",
    "Goals",
    "Non-goals",
    "Acceptance criteria",
    "Constraints",
    "Risks",
)
REQUIRED_DESIGN_HEADINGS = (
    "Approach",
    "Interfaces",
    "Data changes",
    "Task breakdown",
    "Test strategy",
    "Rollback",
)


def test_valid_brief_passes() -> None:
    assert brief_issues(VALID_BRIEF) == []


@pytest.mark.parametrize("heading", REQUIRED_BRIEF_HEADINGS)
def test_missing_brief_section_fails(heading: str) -> None:
    text = VALID_BRIEF.replace(f"## {heading}", f"## Other {heading}")
    assert any(heading.lower().replace("-", " ") in issue.lower() for issue in brief_issues(text))


def test_brief_needs_given_when_then() -> None:
    text = VALID_BRIEF.replace(
        "- Given a cart total of 100, when a 10 percent discount is applied, then the total is 90.",
        "- The discount works.",
    )
    issues = brief_issues(text)
    assert any("Given" in issue for issue in issues)


def test_brief_rejects_placeholders() -> None:
    text = VALID_BRIEF.replace("Rounding errors.", "TODO: fill this in.")
    assert any("TODO" in issue for issue in brief_issues(text))
    text = VALID_BRIEF.replace("Rounding errors.", "Risk: <owner>")
    assert any("<owner>" in issue for issue in brief_issues(text))


def test_brief_ignores_placeholders_in_html_comments() -> None:
    text = VALID_BRIEF.replace(
        "## Risks\n- Rounding errors.",
        "## Risks\n<!-- TODO: remove this comment -->\n- Rounding errors.",
    )
    assert brief_issues(text) == []


def test_brief_requires_non_empty_goals() -> None:
    text = VALID_BRIEF.replace(
        "## Goals\n- Apply a percentage discount to a cart total.",
        "## Goals\n<!-- fill -->",
    )
    assert any("empty" in issue.lower() or "goal" in issue.lower() for issue in brief_issues(text))


def test_brief_accepts_autolinks() -> None:
    text = VALID_BRIEF.replace("Rounding errors.", "See <https://example.com/spec>.")
    assert brief_issues(text) == []


def test_valid_design_passes() -> None:
    assert design_issues(VALID_DESIGN) == []


@pytest.mark.parametrize("heading", REQUIRED_DESIGN_HEADINGS)
def test_missing_design_section_fails(heading: str) -> None:
    text = VALID_DESIGN.replace(f"## {heading}", f"## Other {heading}")
    assert any(heading.lower() in issue.lower() for issue in design_issues(text))


def test_design_needs_named_interface_or_data_change() -> None:
    text = VALID_DESIGN.replace("- `total(cents: int, discount_percent: int = 0) -> int`", "None.")
    issues = design_issues(text)
    assert any("interface or data change" in issue for issue in issues)


def test_design_needs_test_strategy_content() -> None:
    text = VALID_DESIGN.replace(
        "pytest unit tests in `tests/test_price.py`.", "We will check it manually."
    )
    issues = design_issues(text)
    assert any("Test strategy" in issue for issue in issues)


def test_design_needs_non_empty_rollback() -> None:
    text = VALID_DESIGN.replace("Revert the commit that changes `price.py`.", "")
    assert any("Rollback" in issue for issue in design_issues(text))


def test_check_brief_does_not_modify_the_artifact(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    path = write_brief(tmp_path, "add-discount")
    before = path.read_bytes()
    assert_ok(run_cli(tmp_path, "check", "brief", "add-discount"))
    assert path.read_bytes() == before


def test_check_design_does_not_advance_stage(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    assert_ok(run_cli(tmp_path, "check", "brief", "add-discount"))
    write_design(tmp_path, "add-discount")
    assert_ok(run_cli(tmp_path, "check", "design", "add-discount"))
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert payload["stage"] == "specified"


def test_check_plan_requires_brief_first(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    write_design(tmp_path, "add-discount")
    result = assert_code(run_cli(tmp_path, "check", "plan", "add-discount"), 2)
    assert "brief" in result.stderr


def test_check_plan_rejects_cycle(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    assert_ok(run_cli(tmp_path, "check", "brief", "add-discount"))
    write_design(tmp_path, "add-discount")
    from tests.support import write_tasks

    write_tasks(
        tmp_path,
        "add-discount",
        [
            {
                "id": "T1",
                "title": "A",
                "status": "todo",
                "depends_on": ["T2"],
                "acceptance": ["Given a, when b, then c."],
            },
            {
                "id": "T2",
                "title": "B",
                "status": "todo",
                "depends_on": ["T1"],
                "acceptance": ["Given a, when b, then c."],
            },
        ],
    )
    result = assert_code(run_cli(tmp_path, "check", "plan", "add-discount"), 1)
    assert "cycle" in result.stderr
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert payload["stage"] == "specified"


def test_check_plan_cannot_run_after_approval(tmp_path: Path) -> None:
    prepare_planned(tmp_path)
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    result = assert_code(run_cli(tmp_path, "check", "plan", "add-discount"), 2)
    assert "locked" in result.stderr
