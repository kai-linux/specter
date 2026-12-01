"""Grill session state machine, completeness checks, and finalization."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from specter.errors import CheckFailed, ConfigError
from specter.grill import (
    build_work_order,
    check_session,
    finalize_session,
    load_session,
    next_question,
    record_answer,
    render_artifacts,
    start_session,
)
from specter.work_order import load_work_order, validate_work_order, verify_work_order_hash
from tests.support import assert_code, assert_ok, json_stdout, run_cli

ANSWERS: dict[str, Any] = {
    "q.problem": "Customers cannot request a refund without contacting support.",
    "q.users": "Customers who bought within 14 days and want a refund.",
    "q.why_now": "Support is overloaded and refunds take too long.",
    "q.outcome": "A customer can request a refund and receives a refund identifier.",
    "q.success_metric": "Refund requests are created without a support ticket.",
    "q.in_scope": "Refund requests for orders placed within 14 days.",
    "q.non_goals": ["Partial refunds", "Multi-currency refunds", "Refunds after 14 days"],
    "q.dependencies": ["Orders expose purchase timestamps.", "The refund queue is running."],
    "q.constraints": ["No database migration.", "Keep the existing refunds API."],
    "q.nfr": "Requests must be authorized by customer id and complete within 2 seconds.",
    "q.acceptance": [
        "WHEN a customer requests a refund within 14 days THE service SHALL accept it.",
        "IF a customer requests a refund after 14 days THEN THE service SHALL reject it.",
        "WHILE two refunds race THE service SHALL create only one refund per purchase.",
    ],
    "q.acceptance_verification": [
        "AC-1: tests/test_refunds.py::test_accepts",
        "AC-2: tests/test_refunds.py::test_rejects",
        "AC-3: tests/test_refunds.py::test_idempotent",
    ],
    "q.test_commands": ['cmd-test: ["python", "-m", "pytest", "-q"]'],
    "q.red_green": "tests/test_refunds.py::test_accepts fails before and passes after.",
    "q.risks": ["A race creates duplicates — use the purchase lock."],
    "q.security_privacy": ["Responses leak customer ids — authorize by customer id."],
    "q.rollback": "Disable the refund endpoint with the existing feature flag.",
    "q.repository": (
        '{"provider":"bitbucket","url":"https://bitbucket.example.com/scm/proj/refunds.git",'
        '"project":"PROJ","slug":"refunds","base_branch":"main"}'
    ),
    "q.tracker": '{"tracker":"jira","project_key":"PROJ","issue_type":"Task","labels":["specter"]}',
    "q.code_host": (
        '{"code_host":"bitbucket","branch_pattern":"feature/{work_order_id}","pr_target":"main"}'
    ),
    "q.owner": "Kai",
}
CREATED_AT = "2026-12-01T10:00:00Z"


def answer(root: Path, session_id: str, question_id: str, value: Any, **kwargs: Any) -> None:
    if isinstance(value, list):
        record_answer(root, session_id, question_id, ["\n".join(value)], **kwargs)
    else:
        record_answer(root, session_id, question_id, [str(value)], **kwargs)


def complete_session(
    root: Path,
    *,
    skip: tuple[str, ...] = (),
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    session = start_session(
        root,
        intent="Refunds within 14 days",
        owner="Kai",
        now=CREATED_AT,
    )
    data = dict(ANSWERS)
    if overrides:
        data.update(overrides)
    for question_id, value in data.items():
        if question_id in skip:
            continue
        answer(root, session["session_id"], question_id, value)
    return load_session(root, session["session_id"])


def approve(root: Path, session_id: str, spec_hash: str) -> None:
    answer(root, session_id, "q.approval", f"approve {session_id} {spec_hash}")


def test_full_session_finalizes_and_revalidates(tmp_path: Path) -> None:
    session = complete_session(tmp_path)
    session_id = session["session_id"]

    first = check_session(tmp_path, session_id)
    assert first["ok"] is False
    assert any(finding["code"] == "QUESTION_MISSING" for finding in first["findings"])
    assert first["spec_hash"].startswith("sha256:")

    approve(tmp_path, session_id, first["spec_hash"])
    checked = check_session(tmp_path, session_id)
    assert checked["ok"] is True
    assert not [f for f in checked["findings"] if f["severity"] == "error"]

    result = finalize_session(
        tmp_path,
        session_id,
        by="Kai",
        confirm_hash=checked["spec_hash"],
    )
    work_order_path = result["work_order_path"]
    work_order = load_work_order(work_order_path)
    assert validate_work_order(work_order, path=work_order_path) == []
    assert work_order["approval"]["spec_hash"] == checked["spec_hash"]
    assert verify_work_order_hash(work_order, tmp_path) is None
    assert (result["order_directory"] / "brief.md").is_file()
    assert (result["order_directory"] / "tasks.json").is_file()
    assert (result["order_directory"] / "approval.json").is_file()
    assert load_session(tmp_path, session_id)["status"] == "approved"

    again = finalize_session(
        tmp_path,
        session_id,
        by="Kai",
        confirm_hash=checked["spec_hash"],
    )
    assert again["already_approved"] is True


def test_missing_non_goals_is_a_question_finding(tmp_path: Path) -> None:
    session = complete_session(tmp_path, skip=("q.non_goals",))

    checked = check_session(tmp_path, session["session_id"])

    assert checked["ok"] is False
    assert any(
        finding["code"] == "QUESTION_MISSING" and finding["path"] == "answers.q.non_goals"
        for finding in checked["findings"]
    )


def test_vague_acceptance_criteria_are_warned(tmp_path: Path) -> None:
    session = complete_session(
        tmp_path,
        overrides={"q.acceptance": ["It works better.", "It is clean.", "It feels fast."]},
    )

    checked = check_session(tmp_path, session["session_id"])
    approve(tmp_path, session["session_id"], checked["spec_hash"])
    checked = check_session(tmp_path, session["session_id"])

    assert checked["ok"] is True
    assert any(finding["code"] == "AC_WEAK" for finding in checked["findings"])


def test_open_question_blocks_finalize(tmp_path: Path) -> None:
    session = complete_session(tmp_path, skip=("q.non_goals",))
    answer(tmp_path, session["session_id"], "q.non_goals", "owner will decide", open_question=True)
    checked = check_session(tmp_path, session["session_id"])
    assert any(finding["code"] == "OPEN_QUESTION" for finding in checked["findings"])
    with pytest.raises(CheckFailed):
        finalize_session(
            tmp_path,
            session["session_id"],
            by="Kai",
            confirm_hash=checked["spec_hash"] or "sha256:" + "0" * 64,
        )


def test_wrong_confirm_hash_fails(tmp_path: Path) -> None:
    session = complete_session(tmp_path)
    checked = check_session(tmp_path, session["session_id"])
    approve(tmp_path, session["session_id"], checked["spec_hash"])
    checked = check_session(tmp_path, session["session_id"])
    assert checked["ok"] is True

    with pytest.raises(CheckFailed, match="confirm hash"):
        finalize_session(
            tmp_path,
            session["session_id"],
            by="Kai",
            confirm_hash="sha256:" + "0" * 64,
        )


def test_secret_in_an_answer_fails(tmp_path: Path) -> None:
    secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    session = complete_session(
        tmp_path,
        overrides={"q.problem": f"Customers cannot request a refund. Token {secret}"},
    )

    checked = check_session(tmp_path, session["session_id"])

    assert any(finding["code"] == "SECRET_IN_ANSWER" for finding in checked["findings"])


def test_unknown_question_is_rejected(tmp_path: Path) -> None:
    session = start_session(tmp_path, intent="Refunds within 14 days", owner="Kai")

    with pytest.raises(ConfigError, match="unknown grill question"):
        record_answer(tmp_path, session["session_id"], "q.nope", ["anything"])


def test_ids_and_hashes_are_deterministic(tmp_path: Path) -> None:
    first = complete_session(tmp_path)
    second = complete_session(tmp_path)

    first_order = build_work_order(first)
    second_order = build_work_order(second)

    assert first_order["work_order_id"] == second_order["work_order_id"]
    assert render_artifacts(first) == render_artifacts(second)
    assert first_order["approval"]["spec_hash"] == "sha256:" + "0" * 64
    assert next_question(first) is not None


def test_cli_drives_a_session_and_finalizes(tmp_path: Path) -> None:
    started = json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "grill",
                "start",
                "--intent",
                "Refunds within 14 days",
                "--owner",
                "Kai",
                "--json",
            )
        )
    )
    session_id = started["session_id"]
    assert started["next_question"]["id"] == "q.problem"

    for question_id, value in ANSWERS.items():
        if isinstance(value, list):
            value = "\n".join(value)
        assert_ok(
            run_cli(
                tmp_path,
                "grill",
                "record",
                "--session",
                session_id,
                "--question",
                question_id,
                "--answer",
                str(value),
            )
        )

    checked = json_stdout(
        assert_code(
            run_cli(tmp_path, "grill", "check", "--session", session_id, "--json"),
            1,
        )
    )
    assert checked["ok"] is False
    spec_hash = checked["spec_hash"]
    assert spec_hash.startswith("sha256:")

    assert_ok(
        run_cli(
            tmp_path,
            "grill",
            "record",
            "--session",
            session_id,
            "--question",
            "q.approval",
            "--answer",
            f"approve {session_id} {spec_hash}",
        )
    )
    checked = json_stdout(
        assert_ok(run_cli(tmp_path, "grill", "check", "--session", session_id, "--json"))
    )
    assert checked["ok"] is True

    finalized = json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "grill",
                "finalize",
                "--session",
                session_id,
                "--by",
                "Kai",
                "--confirm-hash",
                spec_hash,
                "--json",
            )
        )
    )
    assert finalized["work_order_path"].endswith("work-order.json")
    assert (tmp_path / finalized["work_order_path"]).is_file()


def test_cli_rejects_a_wrong_session_id(tmp_path: Path) -> None:
    result = assert_code(
        run_cli(tmp_path, "grill", "check", "--session", "../escape", "--json"),
        2,
    )
    assert "invalid grill session id" in result.stdout
