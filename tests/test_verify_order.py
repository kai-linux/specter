"""The headless ``verify-work-order`` gate."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from specter.util import sha256_bytes
from specter.work_order import compute_security_privacy_hash, compute_spec_hash
from tests.support import assert_code, assert_ok, json_stdout, run_cli

TEST_FILE = "tests/test_price.py"
TEST_CONTENT = "def test_price():\n    assert True\n"
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def build_order(
    repo: Path,
    *,
    timeout_seconds: int = 5,
    argv: list[str] | None = None,
    red_green_required: bool = True,
    acceptance_map: list[dict[str, Any]] | None = None,
    approval_hash: str | None = None,
    artifacts_override: dict[str, str] | None = None,
) -> tuple[Path, dict[str, Any]]:
    order_id = "wo-20261201-discounts"
    order_dir = repo / ".specter" / "orders" / order_id
    order_dir.mkdir(parents=True, exist_ok=True)
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / TEST_FILE).write_text(TEST_CONTENT, encoding="utf-8")
    (order_dir / "brief.md").write_text("# Brief: discounts\n", encoding="utf-8")
    (order_dir / "design.md").write_text("# Design: discounts\n", encoding="utf-8")
    (order_dir / "tasks.json").write_text('{"schema_version":1,"tasks":[]}\n', encoding="utf-8")

    command = {
        "id": "cmd-test",
        "argv": argv or [sys.executable, "-c", "print('ok')"],
        "timeout_seconds": timeout_seconds,
        "expect": "pass",
    }
    work_order: dict[str, Any] = {
        "schema_version": 1,
        "work_order_id": order_id,
        "created_at": "2026-12-01T09:00:00Z",
        "owner": {"name": "Kai"},
        "repository": {"provider": "local", "slug": "sample", "base_branch": "main"},
        "goal": "Customers can request a refund within 14 days of purchase.",
        "non_goals": ["Partial refunds"],
        "constraints": ["No database migration"],
        "acceptance_criteria": [
            {
                "id": "AC-1",
                "statement": "WHEN a refund is requested THE service SHALL accept it.",
                "format": "ears",
                "priority": "must",
                "verification": {"kind": "test", "ref": TEST_FILE + "::test_price"},
            }
        ],
        "test_plan": {
            "commands": [command],
            "red_green_required": red_green_required,
            "acceptance_map": acceptance_map
            if acceptance_map is not None
            else [{"criterion": "AC-1", "commands": ["cmd-test"], "test_paths": [TEST_FILE]}],
        },
        "risks": [],
        "security_privacy": [],
        "handoff": {"tracker": "file"},
        "execution": {"adapter": "local"},
        "approval": {
            "by": "Kai",
            "at": "2026-12-01T09:30:00Z",
            "spec_hash": "sha256:" + "0" * 64,
            "hash_algorithm": "sha256",
        },
        "artifacts": {
            "brief": f".specter/orders/{order_id}/brief.md",
            "design": f".specter/orders/{order_id}/design.md",
            "tasks": f".specter/orders/{order_id}/tasks.json",
        },
    }
    for name, value in (artifacts_override or {}).items():
        work_order["artifacts"][name] = value
    digest = compute_spec_hash(
        work_order,
        {name: repo / path for name, path in work_order["artifacts"].items()},
    )
    work_order["approval"]["spec_hash"] = approval_hash or digest
    work_order["approval"]["security_privacy_hash"] = compute_security_privacy_hash(work_order)
    order_path = order_dir / "work-order.json"
    order_path.write_text(json.dumps(work_order, indent=2) + "\n", encoding="utf-8")
    return order_path, work_order


def write_evidence(
    path: Path,
    work_order: dict[str, Any],
    *,
    red: bool = True,
    green: bool = True,
    log: str = "",
    test_hash: str | None = None,
) -> Path:
    current = test_hash or f"sha256:{sha256_bytes(TEST_CONTENT.encode())}"
    runs: list[dict[str, Any]] = []
    if red:
        runs.append(
            {
                "id": "red-1",
                "command_id": "cmd-test",
                "result": "fail",
                "started_at": "2026-12-01T10:00:00Z",
                "finished_at": "2026-12-01T10:01:00Z",
                "test_files": {TEST_FILE: current},
                "log": log,
            }
        )
    if green:
        runs.append(
            {
                "id": "green-1",
                "command_id": "cmd-test",
                "result": "pass",
                "started_at": "2026-12-01T10:05:00Z",
                "finished_at": "2026-12-01T10:06:00Z",
                "test_files": {TEST_FILE: current},
                "log": "",
            }
        )
    payload = {
        "schema_version": 1,
        "work_order_id": work_order["work_order_id"],
        "spec_hash": work_order["approval"]["spec_hash"],
        "runs": runs,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def run_gate(
    repo: Path,
    order: Path,
    *,
    evidence: Path | None,
    evidence_out: Path,
) -> Any:
    args: list[object] = [
        "verify-work-order",
        "--work-order",
        str(order),
        "--repo",
        str(repo),
        "--evidence-out",
        str(evidence_out),
        "--json",
    ]
    if evidence is not None:
        args[1:1] = ["--evidence", str(evidence)]
    return run_cli(repo, *args)


def test_red_before_green_passes(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    out = tmp_path / "verification.json"

    payload = json_stdout(assert_ok(run_gate(tmp_path, order, evidence=evidence, evidence_out=out)))

    assert payload["gate"] == "pass"
    assert all(check["ok"] for check in payload["checks"])
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["gate"] == "pass"
    assert written["commands"][0]["result"] == "pass"


def test_green_only_fails(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    evidence = write_evidence(tmp_path / "evidence.json", work_order, red=False)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    red_green = next(check for check in payload["checks"] if check["id"] == "red_green")
    assert red_green["ok"] is False
    assert "no failing" in red_green["detail"]


def test_red_only_fails(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    evidence = write_evidence(tmp_path / "evidence.json", work_order, green=False)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    red_green = next(check for check in payload["checks"] if check["id"] == "red_green")
    assert red_green["ok"] is False
    assert "no passing" in red_green["detail"]


def test_missing_evidence_fails_when_required(tmp_path: Path) -> None:
    order, _work_order = build_order(tmp_path)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=None, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    red_green = next(check for check in payload["checks"] if check["id"] == "red_green")
    assert red_green["ok"] is False


def test_missing_acceptance_mapping_fails(tmp_path: Path) -> None:
    order, work_order = build_order(
        tmp_path,
        acceptance_map=[{"criterion": "AC-9", "commands": ["cmd-test"]}],
    )
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    valid = next(check for check in payload["checks"] if check["id"] == "work_order_valid")
    assert valid["ok"] is False


def test_changed_test_file_fails(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    (tmp_path / TEST_FILE).write_text(
        "def test_price():\n    assert 'weakened'\n", encoding="utf-8"
    )
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    integrity = next(check for check in payload["checks"] if check["id"] == "test_integrity")
    assert integrity["ok"] is False
    assert "changed after the green run" in integrity["detail"]


def test_secret_in_evidence_log_fails(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    evidence = write_evidence(tmp_path / "evidence.json", work_order, log=f"token={FAKE_TOKEN}")
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    secrets = next(check for check in payload["checks"] if check["id"] == "secrets")
    assert secrets["ok"] is False
    assert FAKE_TOKEN not in result.stdout
    assert FAKE_TOKEN not in out.read_text(encoding="utf-8")


def test_command_timeout_fails(tmp_path: Path) -> None:
    order, work_order = build_order(
        tmp_path,
        timeout_seconds=1,
        argv=[sys.executable, "-c", "import time; time.sleep(2)"],
    )
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    command = next(check for check in payload["checks"] if check["id"] == "command_cmd-test")
    assert command["ok"] is False
    assert "timed out" in command["detail"]


def test_artifact_path_escape_fails(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    work_order["artifacts"]["brief"] = "../outside.md"
    order.write_text(json.dumps(work_order, indent=2) + "\n", encoding="utf-8")
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    valid = next(check for check in payload["checks"] if check["id"] == "work_order_valid")
    assert valid["ok"] is False
    assert "escapes" in valid["detail"] or "unsafe" in valid["detail"].lower()


def test_tampered_security_obligations_fail(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path)
    work_order["security_privacy"] = [
        {
            "id": "SP-1",
            "concern": "Refund responses may leak a customer identifier.",
            "mitigation": "Authorize by customer and test the denial path.",
            "severity": "high",
        }
    ]
    order.write_text(json.dumps(work_order, indent=2) + "\n", encoding="utf-8")
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    check = next(check for check in payload["checks"] if check["id"] == "security_privacy_hash")
    assert check["ok"] is False
    assert "mismatch" in check["detail"]


def test_wrong_spec_hash_fails(tmp_path: Path) -> None:
    order, work_order = build_order(tmp_path, approval_hash="sha256:" + "1" * 64)
    evidence = write_evidence(tmp_path / "evidence.json", work_order)
    out = tmp_path / "verification.json"

    result = assert_code(run_gate(tmp_path, order, evidence=evidence, evidence_out=out), 1)

    payload = json.loads(result.stdout)
    spec = next(check for check in payload["checks"] if check["id"] == "spec_hash")
    assert spec["ok"] is False
    assert "mismatch" in spec["detail"]
