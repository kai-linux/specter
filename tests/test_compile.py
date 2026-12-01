"""Spec compiler: local feature artifacts to an approved work order."""

from __future__ import annotations

import json
from pathlib import Path

from specter.compile import acceptance_criteria, section_bullets
from specter.errors import CheckFailed
from specter.work_order import (
    compute_security_privacy_hash,
    load_work_order,
    validate_work_order,
    verify_work_order_hash,
)
from tests.support import (
    assert_code,
    assert_ok,
    json_stdout,
    prepare_approved,
    prepare_planned,
    run_cli,
    write_brief,
)

COMPILE_ARGS = (
    "--owner",
    "kai",
    "--repository",
    "https://bitbucket.example.com/scm/proj/sample.git",
    "--base-branch",
    "main",
    "--tracker",
    "file",
)


def compile_order(tmp_path: Path, *extra: object) -> dict:
    return json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "compile",
                "--feature",
                "add-discount",
                *COMPILE_ARGS,
                "--json",
                *extra,
            )
        )
    )


def test_compile_writes_a_valid_order(tmp_path: Path) -> None:
    prepare_approved(tmp_path)

    payload = compile_order(tmp_path)

    assert payload["order_directory"].startswith(".specter/orders/wo-")
    assert payload["acceptance_criteria"] == 1
    assert payload["spec_hash"].startswith("sha256:")
    order_path = tmp_path / payload["work_order_path"]
    assert order_path.is_file()
    work_order = load_work_order(order_path)
    assert validate_work_order(work_order, path=order_path) == []
    assert work_order["approval"]["spec_hash"] == payload["spec_hash"]
    assert work_order["approval"]["security_privacy_hash"] == payload["security_privacy_hash"]
    assert work_order["approval"]["security_privacy_hash"] == compute_security_privacy_hash(
        work_order
    )
    assert verify_work_order_hash(work_order, tmp_path) is None
    assert work_order["test_plan"]["commands"][0]["argv"] == ["pytest", "-q"]
    assert work_order["artifacts"]["test_plan"].endswith("test-plan.json")
    assert (tmp_path / payload["order_directory"] / "spec-bundle.json").is_file()


def test_compile_requires_a_build_approval(tmp_path: Path) -> None:
    prepare_planned(tmp_path)

    result = assert_code(
        run_cli(
            tmp_path,
            "compile",
            "--feature",
            "add-discount",
            *COMPILE_ARGS,
        ),
        1,
    )

    assert "build approval" in result.stderr


def test_compile_rejects_a_brief_without_acceptance_criteria(tmp_path: Path) -> None:
    prepare_approved(tmp_path)
    write_brief(
        tmp_path,
        "add-discount",
        text="# Brief\n\n## Problem\n\nSomething long enough to be a goal.\n\n"
        "## Non-goals\n\n- Coupons\n\n## Constraints\n\n- None\n\n"
        "## Acceptance criteria\n\n",
    )

    result = assert_code(
        run_cli(
            tmp_path,
            "compile",
            "--feature",
            "add-discount",
            *COMPILE_ARGS,
        ),
        1,
    )

    assert "acceptance criteria" in result.stderr


def test_compile_is_byte_stable_across_runs(tmp_path: Path) -> None:
    prepare_approved(tmp_path)
    first = compile_order(tmp_path)
    first_bytes = (tmp_path / first["work_order_path"]).read_bytes()

    second = compile_order(tmp_path, "--force")

    assert second["work_order_id"] == first["work_order_id"]
    assert second["spec_hash"] == first["spec_hash"]
    assert (tmp_path / second["work_order_path"]).read_bytes() == first_bytes


def test_compile_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    prepare_approved(tmp_path)
    compile_order(tmp_path)

    result = assert_code(
        run_cli(
            tmp_path,
            "compile",
            "--feature",
            "add-discount",
            *COMPILE_ARGS,
        ),
        2,
    )

    assert "already exists" in result.stderr


def test_compile_out_must_stay_under_orders(tmp_path: Path) -> None:
    prepare_approved(tmp_path)

    result = assert_code(
        run_cli(
            tmp_path,
            "compile",
            "--feature",
            "add-discount",
            *COMPILE_ARGS,
            "--out",
            "../escape",
        ),
        2,
    )

    assert "under" in result.stderr


def test_section_helpers_ignore_comments_and_continuations() -> None:
    brief = """# Brief

## Acceptance criteria
<!-- - ignored example -->
- Given a cart, when a discount is applied,
  then the total is lower.
- Plain criterion.

## Risks
- none
"""
    assert section_bullets(brief, "acceptance criteria") == [
        "Given a cart, when a discount is applied, then the total is lower.",
        "Plain criterion.",
    ]
    criteria = acceptance_criteria(brief)
    assert [criterion["id"] for criterion in criteria] == ["AC-1", "AC-2"]
    assert criteria[0]["format"] == "gherkin"


def test_acceptance_criteria_rejects_empty_brief() -> None:
    try:
        acceptance_criteria("# Brief\n")
    except CheckFailed as exc:
        assert "acceptance criteria" in str(exc)
    else:  # pragma: no cover - failure path
        raise AssertionError("expected CheckFailed")


def test_compile_uses_local_state_created_at_for_the_order_id(tmp_path: Path) -> None:
    prepare_approved(tmp_path)
    state = json.loads(
        (tmp_path / ".specter/local/features/add-discount/state.json").read_text(encoding="utf-8")
    )

    payload = compile_order(tmp_path)

    expected_date = state["created_at"][:10].replace("-", "")
    assert payload["work_order_id"].startswith(f"wo-{expected_date}-")


def test_compile_out_name_must_match_the_order_id(tmp_path: Path) -> None:
    prepare_approved(tmp_path)

    result = assert_code(
        run_cli(
            tmp_path,
            "compile",
            "--feature",
            "add-discount",
            *COMPILE_ARGS,
            "--out",
            ".specter/orders/not-the-id",
        ),
        2,
    )

    assert "must match the work order id" in result.stderr


def test_compile_requires_a_project_key_for_jira(tmp_path: Path) -> None:
    prepare_approved(tmp_path)

    result = assert_code(
        run_cli(
            tmp_path,
            "compile",
            "--feature",
            "add-discount",
            "--owner",
            "kai",
            "--repository",
            "https://bitbucket.example.com/scm/proj/sample.git",
            "--tracker",
            "jira",
        ),
        2,
    )

    assert "--project-key" in result.stderr
