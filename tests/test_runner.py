"""Command execution: expectations, timeouts, truncation, redaction, cwd."""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pytest

from specter.errors import UsageError
from specter.runner import run_command
from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    run_cli,
    set_commands,
)

FAKE_GITHUB_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def test_run_pass_and_fail(tmp_path: Path) -> None:
    passed = run_command(
        [sys.executable, "-c", "print('hello')"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=10_000,
    )
    assert passed.result == "pass"
    assert passed.exit_code == 0
    assert "hello" in passed.stdout
    failed = run_command(
        [sys.executable, "-c", "import sys; sys.exit(3)"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=10_000,
    )
    assert failed.result == "fail"
    assert failed.exit_code == 3


def test_command_not_found_is_captured(tmp_path: Path) -> None:
    result = run_command(
        ["definitely-not-a-real-binary-for-specter-tests"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    assert result.result == "fail"
    assert result.exit_code == 127
    assert result.error is not None
    assert "command not found" in result.stderr


def test_timeout_kills_and_marks_run(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_command(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=tmp_path,
        timeout_seconds=1,
        max_output_bytes=1000,
    )
    elapsed = time.monotonic() - started
    assert result.timed_out is True
    assert result.result == "fail"
    assert result.exit_code == 124
    assert elapsed < 8
    assert "timed out" in result.stderr


def test_large_output_is_truncated(tmp_path: Path) -> None:
    result = run_command(
        [sys.executable, "-c", "print('x' * 5000)"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=200,
    )
    assert result.truncated is True
    assert result.stdout_truncated is True
    assert result.stdout_bytes > 5000
    assert "truncated at 200 bytes" in result.stdout
    assert len(result.stdout.encode("utf-8")) < 5000


def test_non_utf8_output_is_decoded_with_replacement(tmp_path: Path) -> None:
    result = run_command(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfe')"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    assert result.decoding_errors is True
    assert result.result == "pass"


def test_shell_metacharacters_are_literal(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    payload = f"a;b && c; touch {marker}"
    result = run_command(
        [sys.executable, "-c", "import sys; print(sys.argv[1])", payload],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    assert payload in result.stdout
    assert not marker.exists()


def test_argv_validation(tmp_path: Path) -> None:
    with pytest.raises(UsageError):
        run_command([], cwd=tmp_path, timeout_seconds=10, max_output_bytes=1000)
    with pytest.raises(UsageError):
        run_command(
            [sys.executable, "bad\x00arg"],
            cwd=tmp_path,
            timeout_seconds=10,
            max_output_bytes=1000,
        )


def test_cli_red_expectation_and_evidence(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "fail",
            "--json",
            "--",
            sys.executable,
            "-c",
            "import sys; sys.exit(1)",
        )
    )
    payload = json_stdout(result)
    assert payload["ok"] is True
    assert payload["result"] == "fail"
    assert payload["matched_expectation"] is True
    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{6}", payload["run_id"])
    assert payload["command"][-1] == "import sys; sys.exit(1)"
    for name in ("brief.md", "design.md", "tasks.json"):
        assert name in payload["artifacts"]
    evidence_path = tmp_path / payload["evidence_path"]
    log_path = tmp_path / payload["log_path"]
    assert evidence_path.is_file()
    assert log_path.is_file()
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["run_id"] == payload["run_id"]
    assert len(evidence["stdout_sha256"]) == 64


def test_cli_expectation_mismatch_returns_one(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_code(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "fail",
            "--json",
            "--",
            sys.executable,
            "-c",
            "print('green')",
        ),
        1,
    )
    payload = json_stdout(result)
    assert payload["ok"] is False
    assert payload["matched_expectation"] is False
    assert payload["result"] == "pass"


def test_cli_missing_binary_is_recorded_not_crashed(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "any",
            "--json",
            "--",
            "definitely-not-a-real-binary",
        )
    )
    payload = json_stdout(result)
    assert payload["result"] == "fail"
    assert payload["exit_code"] == 127
    assert "command not found" in payload["error"]


def test_cli_output_redaction_and_command_redaction(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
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
    assert FAKE_GITHUB_TOKEN not in json.dumps(payload)
    log_text = (tmp_path / payload["log_path"]).read_text(encoding="utf-8")
    assert FAKE_GITHUB_TOKEN not in log_text
    assert "[REDACTED:github-token]" in log_text
    assert payload["redactions"] >= 2


def test_cli_no_environment_dump(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    canary = "specter-test-canary-not-a-secret"
    result = assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--json",
            "--",
            sys.executable,
            "-c",
            "print('ok')",
            extra_env={"SPECTER_TEST_CANARY": canary},
        )
    )
    payload = json_stdout(result)
    assert canary not in (tmp_path / payload["log_path"]).read_text(encoding="utf-8")


def test_cli_cwd_is_contained(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    subdir = tmp_path / "src"
    subdir.mkdir()
    result = assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--cwd",
            "src",
            "--json",
            "--",
            sys.executable,
            "-c",
            "print('in subdir')",
        )
    )
    payload = json_stdout(result)
    assert payload["cwd"] == "src"
    assert_code(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--cwd",
            "..",
            "--",
            sys.executable,
            "-c",
            "print('no')",
        ),
        2,
    )


def test_cli_timeout_marks_evidence(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    set_commands(tmp_path, timeout_seconds=1)
    result = assert_code(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--json",
            "--",
            sys.executable,
            "-c",
            "import time; time.sleep(5)",
        ),
        1,
    )
    payload = json_stdout(result)
    assert payload["timed_out"] is True
    assert payload["result"] == "fail"


def test_cli_truncation_and_non_utf8(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    set_commands(tmp_path, max_output_bytes=300)
    result = assert_ok(
        run_cli(
            tmp_path,
            "run",
            "add-discount",
            "--kind",
            "test",
            "--expect",
            "pass",
            "--json",
            "--",
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(b'\\xff' + b'x' * 5000)",
        )
    )
    payload = json_stdout(result)
    assert payload["truncated"] is True
    assert payload["decoding_errors"] is True


def test_run_requires_separator(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_code(
        run_cli(tmp_path, "run", "add-discount", "--kind", "test", "--expect", "pass"),
        2,
    )
    assert "after '--'" in result.stderr
