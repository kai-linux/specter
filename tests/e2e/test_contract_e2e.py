"""End-to-end contract path: producer -> handoff -> fake agent -> gate.

The fake agent is deterministic; no model, network, or tracker is involved.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from specter.ledger import events, verify_ledger
from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    run_cli,
    set_commands,
    write_brief,
    write_design,
    write_tasks,
)

SLUG = "discount"
WORK_ORDER_INTENT = "Refunds within 14 days"
AGENT = Path(__file__).resolve().parent / "fake_contract_agent.py"
TEST_PATH = "tests/test_discount.py"


def contract_answers() -> dict[str, Any]:
    command = json.dumps([sys.executable, "-m", "pytest", "-q", TEST_PATH])
    return {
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
            "WHEN a customer requests a refund within 14 days "
            f"THE service SHALL accept it in {TEST_PATH}.",
            "IF a customer requests a refund after 14 days THEN THE service SHALL reject it.",
            "WHILE two refunds race THE service SHALL create only one refund per purchase.",
        ],
        "q.acceptance_verification": [
            f"AC-1: {TEST_PATH}::test_discount",
            f"AC-2: {TEST_PATH}::test_discount",
            f"AC-3: {TEST_PATH}::test_discount",
        ],
        "q.test_commands": [f"cmd-test: {command}"],
        "q.red_green": f"{TEST_PATH}::test_discount fails before and passes after.",
        "q.risks": ["A race creates duplicates — use the purchase lock."],
        "q.security_privacy": ["Responses leak customer ids — authorize by customer id."],
        "q.rollback": "Disable the refund endpoint with the existing feature flag.",
        "q.repository": ('{"provider":"local","slug":"contract-e2e","base_branch":"main"}'),
        "q.tracker": '{"tracker":"file"}',
        "q.code_host": '{"code_host":"local"}',
        "q.owner": "Kai",
    }


def record_all(root: Path, session_id: str) -> None:
    for question_id, value in contract_answers().items():
        if isinstance(value, list):
            value = "\n".join(value)
        assert_ok(
            run_cli(
                root,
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


def grill_order(root: Path) -> Path:
    started = json_stdout(
        assert_ok(
            run_cli(
                root,
                "grill",
                "start",
                "--intent",
                WORK_ORDER_INTENT,
                "--owner",
                "Kai",
                "--json",
            )
        )
    )
    session_id = started["session_id"]
    record_all(root, session_id)
    checked = json_stdout(
        assert_code(run_cli(root, "grill", "check", "--session", session_id, "--json"), 1)
    )
    spec_hash = checked["spec_hash"]
    security_hash = checked["security_privacy_hash"]
    assert_ok(
        run_cli(
            root,
            "grill",
            "review",
            "--session",
            session_id,
            "--overall",
            "PASS",
            "--json",
        )
    )
    assert_ok(
        run_cli(
            root,
            "grill",
            "record",
            "--session",
            session_id,
            "--question",
            "q.approval",
            "--answer",
            f"approve {session_id} {spec_hash} {security_hash}",
        )
    )
    checked = json_stdout(
        assert_ok(run_cli(root, "grill", "check", "--session", session_id, "--json"))
    )
    assert checked["ok"] is True
    finalized = json_stdout(
        assert_ok(
            run_cli(
                root,
                "grill",
                "finalize",
                "--session",
                session_id,
                "--by",
                "Kai",
                "--confirm-hash",
                spec_hash,
                "--confirm-security-hash",
                security_hash,
                "--json",
            )
        )
    )
    return root / finalized["work_order_path"]


def compile_order(root: Path) -> Path:
    assert_ok(run_cli(root, "check", "brief", SLUG))
    assert_ok(run_cli(root, "check", "plan", SLUG))
    assert_ok(run_cli(root, "approve", SLUG, "--gate", "design", "--by", "Kai"))
    assert_ok(run_cli(root, "approve", SLUG, "--gate", "build", "--by", "Kai"))
    compiled = json_stdout(
        assert_ok(
            run_cli(
                root,
                "compile",
                "--feature",
                SLUG,
                "--owner",
                "Kai",
                "--repository",
                str(root),
                "--base-branch",
                "main",
                "--tracker",
                "file",
                "--code-host",
                "local",
                "--json",
            )
        )
    )
    return root / compiled["work_order_path"]


def handoff_file(root: Path, order: Path) -> None:
    assert_ok(
        run_cli(
            root,
            "handoff",
            "--work-order",
            str(order),
            "--repo",
            str(root),
            "--tracker",
            "file",
            "--json",
        )
    )
    assert (order.parent / "handoff.json").is_file()


def run_agent(root: Path, order: Path, evidence: Path, *flags: str) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(AGENT),
            "--repo",
            str(root),
            "--work-order",
            str(order),
            "--evidence",
            str(evidence),
            *flags,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def verify(root: Path, order: Path, evidence: Path, out: Path) -> Any:
    return run_cli(
        root,
        "verify-work-order",
        "--work-order",
        str(order),
        "--repo",
        str(root),
        "--evidence",
        str(evidence),
        "--evidence-out",
        str(out),
        "--json",
    )


def test_grill_to_verified_contract(tmp_path: Path) -> None:
    order = grill_order(tmp_path)
    assert_ok(run_cli(tmp_path, "work-order", "validate", "--path", str(order), "--json"))
    handoff_file(tmp_path, order)

    evidence = tmp_path / "evidence.json"
    run_agent(tmp_path, order, evidence)
    out = tmp_path / "verification.json"
    payload = json_stdout(assert_ok(verify(tmp_path, order, evidence, out)))

    assert payload["gate"] == "pass"
    assert all(check["ok"] for check in payload["checks"])
    assert (order.parent / "handoff.json").is_file()
    assert (tmp_path / TEST_PATH).is_file()

    ledger = tmp_path / ".specter" / "ledger.jsonl"
    assert ledger.is_file()
    assert verify_ledger(ledger) == []
    assert [entry["event"] for entry in events(ledger)] == [
        "grill.reviewed",
        "work_order.approved",
        "work_order.handed_off",
        "work_order.verification",
    ]
    assert json_stdout(assert_ok(run_cli(tmp_path, "ledger", "verify", "--json")))["ok"] is True

    # A test file changed after the green run is a gate failure.
    (tmp_path / TEST_PATH).write_text(
        (tmp_path / TEST_PATH).read_text(encoding="utf-8") + "\n# changed after green\n",
        encoding="utf-8",
    )
    changed = json_stdout(assert_code(verify(tmp_path, order, evidence, out), 1))
    integrity = next(check for check in changed["checks"] if check["id"] == "test_integrity")
    assert integrity["ok"] is False
    assert events(ledger)[-1]["event"] == "work_order.verification"
    assert events(ledger)[-1]["payload"]["gate"] == "fail"


def test_grill_contract_rejects_green_only(tmp_path: Path) -> None:
    order = grill_order(tmp_path)
    handoff_file(tmp_path, order)
    evidence = tmp_path / "green-only.json"
    run_agent(tmp_path, order, evidence, "--skip-red")

    payload = json_stdout(
        assert_code(verify(tmp_path, order, evidence, tmp_path / "verification.json"), 1)
    )

    red_green = next(check for check in payload["checks"] if check["id"] == "red_green")
    assert red_green["ok"] is False


def test_compile_to_verified_contract(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, SLUG)
    write_brief(
        tmp_path,
        SLUG,
        text=(
            "# Brief: Discount\n\n"
            "## Problem\n\n"
            "Checkout has no way to apply a percentage discount.\n\n"
            "## Goals\n\n"
            "- Apply a percentage discount to a cart total.\n\n"
            "## Non-goals\n\n"
            "- Coupon codes.\n\n"
            "## Acceptance criteria\n\n"
            f"- Given a cart total of 100, when a 10 percent discount is applied, then the "
            f"total is 90 in {TEST_PATH} before the implementation.\n\n"
            "## Constraints\n\n"
            "- Standard library only.\n\n"
            "## Risks\n\n"
            "- Rounding errors.\n"
        ),
    )
    write_design(tmp_path, SLUG)
    write_tasks(tmp_path, SLUG)
    set_commands(tmp_path, [sys.executable, "-m", "pytest", "-q", TEST_PATH])

    order = compile_order(tmp_path)
    assert_ok(run_cli(tmp_path, "work-order", "validate", "--path", str(order), "--json"))
    handoff_file(tmp_path, order)

    evidence = tmp_path / "compile-evidence.json"
    run_agent(tmp_path, order, evidence)
    payload = json_stdout(
        assert_ok(verify(tmp_path, order, evidence, tmp_path / "compile-verification.json"))
    )
    assert payload["gate"] == "pass"
    ledger = tmp_path / ".specter" / "ledger.jsonl"
    approved = [entry for entry in events(ledger) if entry["event"] == "work_order.approved"]
    assert approved and approved[-1]["payload"]["source"] == "compile"
