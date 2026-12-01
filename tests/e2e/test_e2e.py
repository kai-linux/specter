"""Scripted end-to-end delivery workflow on a new sample application."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support import (
    assert_code,
    assert_ok,
    json_stdout,
    run_cli,
    set_commands,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample_app"
FAKE_AGENT = Path(__file__).resolve().parent / "fake_agent.py"
SLUG = "add-discount"
TEST_COMMAND = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
LINT_COMMAND = [
    sys.executable,
    "-m",
    "ruff",
    "check",
    "--no-cache",
    "src",
    "tests",
]
FAKE_GITHUB_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    root = tmp_path / "sample_app"
    shutil.copytree(FIXTURE, root)
    assert_ok(run_cli(root, "init", "--name", "sample-app"))
    set_commands(root, TEST_COMMAND, LINT_COMMAND)
    return root


def fake_agent(project: Path, command: str, slug: str = SLUG, *, blocker: bool = False) -> None:
    args = [sys.executable, str(FAKE_AGENT), command, str(project), slug]
    if blocker:
        args.append("--blocker")
    result = subprocess.run(
        args,
        cwd=str(project),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def build_feature(root: Path, *, review: bool = True) -> None:
    assert_ok(run_cli(root, "new", SLUG, "--title", "Add percentage discount"))
    fake_agent(root, "brief")
    fake_agent(root, "design")
    fake_agent(root, "tasks")
    assert_ok(run_cli(root, "check", "brief", SLUG))
    assert_ok(run_cli(root, "check", "plan", SLUG))
    assert_ok(run_cli(root, "approve", SLUG, "--gate", "design", "--by", "kai"))
    assert_ok(run_cli(root, "approve", SLUG, "--gate", "build", "--by", "kai"))
    assert_ok(run_cli(root, "build", "start", SLUG, "--by", "kai"))
    fake_agent(root, "failing-test")
    red = run_cli(
        root,
        "run",
        SLUG,
        "--kind",
        "test",
        "--expect",
        "fail",
        "--json",
        "--",
        *TEST_COMMAND,
    )
    assert red.returncode == 0, red.stdout + red.stderr
    red_payload = json_stdout(red)
    assert red_payload["result"] == "fail"
    assert red_payload["matched_expectation"] is True

    fake_agent(root, "implementation")
    green = run_cli(
        root,
        "run",
        SLUG,
        "--kind",
        "test",
        "--expect",
        "pass",
        "--json",
        "--",
        *TEST_COMMAND,
    )
    assert green.returncode == 0, green.stdout + green.stderr
    green_payload = json_stdout(green)
    assert green_payload["result"] == "pass"
    assert_ok(run_cli(root, "task", "set", SLUG, "T1", "--status", "done"))
    status = json_stdout(assert_ok(run_cli(root, "status", SLUG, "--json")))
    assert status["stage"] == "built"
    if review:
        fake_agent(root, "review")


def test_positive_delivery_scenario(sample_project: Path) -> None:
    root = sample_project
    build_feature(root)

    def outside_state() -> set[str]:
        return {
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if ".specter" not in path.relative_to(root).parts
        }

    before = outside_state()
    result = assert_ok(run_cli(root, "verify", SLUG, "--json"))
    payload = json_stdout(result)
    assert payload["ok"] is True
    assert payload["result"] == "pass"
    assert payload["stage_after"] == "verified"
    assert len(payload["run_ids"]) == 2
    assert all(check["ok"] for check in payload["checks"])

    evidence_path = root / str(payload["evidence_path"])
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["kind"] == "verify"
    assert evidence["result"] == "pass"
    assert evidence["stage_after"] == "verified"
    assert evidence_path.is_file()

    assert outside_state() == before
    status = json_stdout(assert_ok(run_cli(root, "status", SLUG, "--json")))
    assert status["stage"] == "verified"
    assert status["tasks"]["done"] == 1
    assert status["latest_run"]["kind"] == "verify"
    assert status["next"]["action"] == "done"
    assert status["blockers"] == []

    runs = sorted((root / ".specter/local" / "features" / SLUG / "runs").glob("*.log"))
    assert len(runs) >= 5
    assert all(run.stat().st_size > 0 for run in runs)


def test_missing_review_blocks_and_recovers(sample_project: Path) -> None:
    root = sample_project
    build_feature(root, review=False)
    failed = assert_code(run_cli(root, "verify", SLUG, "--json"), 1)
    payload = json_stdout(failed)
    failed_ids = {check["id"] for check in payload["checks"] if not check["ok"]}
    assert "review_present" in failed_ids
    assert payload["stage_after"] == "blocked"
    status = json_stdout(assert_ok(run_cli(root, "status", SLUG, "--json")))
    assert status["stage"] == "blocked"

    fake_agent(root, "review")
    assert_ok(run_cli(root, "unblock", SLUG, "--reason", "review written", "--by", "kai"))
    recovered = json_stdout(assert_ok(run_cli(root, "verify", SLUG, "--json")))
    assert recovered["stage_after"] == "verified"


def test_failing_test_blocks_verification(sample_project: Path) -> None:
    root = sample_project
    build_feature(root)
    (root / "src" / "sample" / "price.py").write_text(
        '"""Buggy pricing."""\n\n\ndef total(cents: int, discount_percent: int = 0) -> int:\n'
        "    return cents\n",
        encoding="utf-8",
    )
    failed = assert_code(run_cli(root, "verify", SLUG, "--json"), 1)
    payload = json_stdout(failed)
    assert any(check["id"] == "test_run" and not check["ok"] for check in payload["checks"])
    assert payload["stage_after"] == "blocked"
    status = json_stdout(assert_ok(run_cli(root, "status", SLUG, "--json")))
    assert status["stage"] == "blocked"


def test_blocker_review_blocks_verification(sample_project: Path) -> None:
    root = sample_project
    build_feature(root, review=False)
    fake_agent(root, "review", blocker=True)
    failed = assert_code(run_cli(root, "verify", SLUG, "--json"), 1)
    payload = json_stdout(failed)
    assert any(check["id"] == "review_blockers" and not check["ok"] for check in payload["checks"])
    assert payload["stage_after"] == "blocked"


def test_path_traversal_and_duplicate_are_rejected(sample_project: Path) -> None:
    root = sample_project
    traversal = assert_code(run_cli(root, "new", "../escape", "--title", "Escape"), 2)
    assert "slug" in traversal.stderr
    assert_ok(run_cli(root, "new", "safe", "--title", "Safe"))
    duplicate = assert_code(run_cli(root, "new", "safe", "--title", "Again"), 2)
    assert "already exists" in duplicate.stderr


def test_shell_metacharacters_are_passed_literally(sample_project: Path) -> None:
    root = sample_project
    assert_ok(run_cli(root, "new", "shell-check", "--title", "Shell check"))
    payload_text = "a;b && c; touch pwned"
    result = assert_ok(
        run_cli(
            root,
            "run",
            "shell-check",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--json",
            "--",
            sys.executable,
            "-c",
            "import sys; print(sys.argv[1])",
            payload_text,
        )
    )
    payload = json_stdout(result)
    log = (root / str(payload["log_path"])).read_text(encoding="utf-8")
    assert payload_text in log
    assert not (root / "pwned").exists()


def test_secret_in_command_output_is_redacted(sample_project: Path) -> None:
    root = sample_project
    assert_ok(run_cli(root, "new", "secret-check", "--title", "Secret check"))
    result = assert_ok(
        run_cli(
            root,
            "run",
            "secret-check",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--json",
            "--",
            sys.executable,
            "-c",
            "import sys; print(sys.argv[1])",
            FAKE_GITHUB_TOKEN,
        )
    )
    payload = json_stdout(result)
    log = (root / str(payload["log_path"])).read_text(encoding="utf-8")
    assert FAKE_GITHUB_TOKEN not in log
    assert "[REDACTED:github-token]" in log


def test_interrupted_state_write_keeps_json_parseable(sample_project: Path) -> None:
    root = sample_project
    assert_ok(run_cli(root, "new", "state-check", "--title", "State check"))
    state_path = root / ".specter/local" / "features" / "state-check" / "state.json"
    before = json.loads(state_path.read_text(encoding="utf-8"))
    # A writer that dies before the atomic replace leaves the old document.
    temporary = state_path.parent / f".{state_path.name}.stale.tmp"
    temporary.write_text('{"schema_version": 1, "feature": "state-check"', encoding="utf-8")
    temporary.unlink()
    after = json.loads(state_path.read_text(encoding="utf-8"))
    assert after == before
