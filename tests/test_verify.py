"""Verification checks, blocking, evidence, and recovery."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    prepare_approved,
    prepare_built,
    prepare_planned,
    run_cli,
    set_commands,
    write_brief,
    write_design,
    write_review,
    write_tasks,
)

FAKE_AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"


def check(payload: dict[str, object], check_id: str) -> dict[str, object]:
    checks = payload["checks"]
    assert isinstance(checks, list)
    for item in checks:
        assert isinstance(item, dict)
        if item.get("id") == check_id:
            return item
    raise AssertionError(f"check {check_id!r} not found in {checks}")


def test_clean_verification_sets_verified(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    result = assert_ok(run_cli(tmp_path, "verify", "add-discount", "--json"))
    payload = json_stdout(result)
    assert payload["ok"] is True
    assert payload["result"] == "pass"
    assert payload["stage_before"] == "built"
    assert payload["stage_after"] == "verified"
    assert check(payload, "test_run")["ok"] is True
    assert check(payload, "lint_run")["ok"] is True
    assert payload["run_ids"] and len(payload["run_ids"]) == 2
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "verified"
    evidence = json.loads((tmp_path / str(payload["evidence_path"])).read_text(encoding="utf-8"))
    assert evidence["kind"] == "verify"
    assert evidence["result"] == "pass"
    assert all(item["ok"] for item in evidence["checks"])
    log = (tmp_path / str(payload["log_path"])).read_text(encoding="utf-8")
    assert "PASS test_run" in log


def test_second_verification_is_a_noop(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    assert_ok(run_cli(tmp_path, "verify", "add-discount"))
    payload = json_stdout(assert_ok(run_cli(tmp_path, "verify", "add-discount", "--json")))
    assert payload["ok"] is True
    assert payload["already_verified"] is True
    assert payload["run_ids"] == []
    assert check(payload, "already_verified")["ok"] is True


def test_missing_review_blocks_then_recovers(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert payload["ok"] is False
    assert payload["stage_after"] == "blocked"
    assert check(payload, "review_present")["ok"] is False
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "blocked"
    assert status["blocked_reason"] is not None

    write_review(tmp_path)
    assert_ok(
        run_cli(
            tmp_path,
            "unblock",
            "add-discount",
            "--reason",
            "review written",
            "--by",
            "kai",
        )
    )
    recovered = assert_ok(run_cli(tmp_path, "verify", "add-discount", "--json"))
    assert json_stdout(recovered)["stage_after"] == "verified"


def test_failing_test_blocks(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    set_commands(tmp_path, test_command=[sys.executable, "-c", "import sys; sys.exit(4)"])
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert check(payload, "test_run")["ok"] is False
    assert payload["stage_after"] == "blocked"
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "blocked"


def test_failing_lint_blocks(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    set_commands(tmp_path, lint_command=[sys.executable, "-c", "import sys; sys.exit(3)"])
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert check(payload, "test_run")["ok"] is True
    assert check(payload, "lint_run")["ok"] is False
    assert payload["stage_after"] == "blocked"


def test_lint_not_configured_is_skipped(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    config_path = tmp_path / ".specter/local" / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["commands"]["lint"] = []
    config_path.write_text(json.dumps(config), encoding="utf-8")
    payload = json_stdout(assert_ok(run_cli(tmp_path, "verify", "add-discount", "--json")))
    assert check(payload, "lint_run")["ok"] is True
    assert "not configured" in str(check(payload, "lint_run")["detail"])


def test_missing_approval_blocks(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    state_path = tmp_path / ".specter/local" / "features" / "add-discount" / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["approvals"] = {}
    state_path.write_text(json.dumps(state), encoding="utf-8")
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert check(payload, "design_approval")["ok"] is False
    assert check(payload, "build_approval")["ok"] is False
    assert payload["stage_after"] == "blocked"


def test_incomplete_tasks_block(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    assert_ok(run_cli(tmp_path, "check", "brief", "add-discount"))
    write_design(tmp_path, "add-discount")
    write_tasks(
        tmp_path,
        "add-discount",
        [
            {
                "id": "T1",
                "title": "First",
                "status": "todo",
                "depends_on": [],
                "acceptance": ["Given a, when b, then c."],
            },
            {
                "id": "T2",
                "title": "Second",
                "status": "todo",
                "depends_on": ["T1"],
                "acceptance": ["Given a, when b, then d."],
            },
        ],
    )
    assert_ok(run_cli(tmp_path, "check", "plan", "add-discount"))
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "build", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "build", "start", "add-discount", "--by", "kai"))
    set_commands(tmp_path)
    assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--",
            sys.executable,
            "-c",
            "print('green')",
        )
    )
    assert_ok(run_cli(tmp_path, "task", "set", "add-discount", "T1", "--status", "done"))
    write_review(tmp_path)
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert check(payload, "tasks_done")["ok"] is False
    assert payload["stage_after"] == "blocked"


def test_review_blocker_blocks(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(
        tmp_path,
        findings=[
            {
                "severity": "blocker",
                "code": "AC_NOT_COVERED",
                "message": "Acceptance criterion 2 has no test.",
                "path": "tests/test_price.py",
                "line": 10,
            }
        ],
    )
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert check(payload, "review_blockers")["ok"] is False
    assert "AC_NOT_COVERED" in str(check(payload, "review_blockers")["detail"])
    assert payload["stage_after"] == "blocked"


def test_major_and_minor_findings_do_not_block(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(
        tmp_path,
        findings=[
            {
                "severity": "major",
                "code": "MAJOR",
                "message": "Could be faster.",
            },
            {
                "severity": "minor",
                "code": "MINOR",
                "message": "Style.",
            },
        ],
    )
    payload = json_stdout(assert_ok(run_cli(tmp_path, "verify", "add-discount", "--json")))
    assert payload["stage_after"] == "verified"
    assert check(payload, "review_blockers")["ok"] is True


def test_secret_in_artifact_blocks(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    brief = tmp_path / ".specter/local" / "features" / "add-discount" / "brief.md"
    brief.write_text(
        brief.read_text(encoding="utf-8") + f"\nKey: {FAKE_AWS_KEY}\n",
        encoding="utf-8",
    )
    result = assert_code(run_cli(tmp_path, "verify", "add-discount", "--json"), 1)
    payload = json_stdout(result)
    assert check(payload, "secret_scan")["ok"] is False
    assert "brief.md" in str(check(payload, "secret_scan")["detail"])
    assert FAKE_AWS_KEY not in json.dumps(payload)


def test_verify_refuses_wrong_stage(tmp_path: Path) -> None:
    prepare_approved(tmp_path)
    result = assert_code(run_cli(tmp_path, "verify", "add-discount"), 2)
    assert "requires stage" in result.stderr


def test_verify_refuses_blocked_feature(tmp_path: Path) -> None:
    prepare_planned(tmp_path)
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "block", "add-discount", "--reason", "hold", "--by", "kai"))
    result = assert_code(run_cli(tmp_path, "verify", "add-discount"), 2)
    assert "blocked" in result.stderr


def test_verify_runs_fresh_commands(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)
    counter = tmp_path / "counter.txt"
    script = (
        "from pathlib import Path; "
        "p = Path('counter.txt'); "
        "p.write_text(str(int(p.read_text()) + 1 if p.exists() else 1))"
    )
    set_commands(tmp_path, test_command=[sys.executable, "-c", script])
    assert_ok(run_cli(tmp_path, "verify", "add-discount"))
    assert counter.read_text(encoding="utf-8") == "1"


def test_verify_does_not_write_outside_state(tmp_path: Path) -> None:
    prepare_built(tmp_path)
    write_review(tmp_path)

    def snapshot() -> set[str]:
        root = tmp_path.resolve()
        return {
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if ".specter" not in path.relative_to(root).parts
        }

    before = snapshot()
    assert_ok(run_cli(tmp_path, "verify", "add-discount"))
    assert snapshot() == before
