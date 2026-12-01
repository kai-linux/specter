"""Evidence record shape, hashing, ordering, and corruption handling."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from specter.errors import ConfigError
from specter.evidence import (
    build_run_evidence,
    latest_run,
    new_run_id,
    read_evidence,
    summarize_run,
    write_run_evidence,
)
from specter.runner import run_command
from tests.support import init_project, new_feature


def test_run_id_format_and_uniqueness() -> None:
    first = new_run_id("2026-12-01T08:00:00.000000Z")
    second = new_run_id("2026-12-01T08:00:00.000000Z")
    assert first.startswith("20261201T080000Z-")
    assert len(first) == len("20261201T080000Z-") + 6
    assert first != second


def test_evidence_shape_and_artifacts(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    run = run_command(
        [sys.executable, "-c", "print('ok')"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    evidence = build_run_evidence(tmp_path, "add-discount", kind="test", expect="pass", result=run)
    expected = {
        "schema_version",
        "run_id",
        "feature",
        "kind",
        "command",
        "cwd",
        "expect",
        "exit_code",
        "result",
        "matched_expectation",
        "duration_ms",
        "started_at",
        "finished_at",
        "stdout_sha256",
        "stderr_sha256",
        "stdout_bytes",
        "stderr_bytes",
        "truncated",
        "artifacts",
    }
    assert expected <= set(evidence)
    assert evidence["cwd"] == "."
    assert set(evidence["artifacts"]) == {"brief.md", "design.md", "tasks.json"}
    evidence_path, log_path = write_run_evidence(tmp_path, "add-discount", evidence, run)
    assert evidence_path.is_file()
    assert log_path.is_file()
    assert new_run_id("2026-12-01T08:00:00.000000Z") != evidence["run_id"]


def test_artifact_hashes_change_after_edit(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    run = run_command(
        [sys.executable, "-c", "print('ok')"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    first = build_run_evidence(tmp_path, "add-discount", kind="test", expect="pass", result=run)
    brief = tmp_path / ".specter/local" / "features" / "add-discount" / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")
    second = build_run_evidence(tmp_path, "add-discount", kind="test", expect="pass", result=run)
    assert first["artifacts"]["brief.md"] != second["artifacts"]["brief.md"]


def test_latest_run_orders_by_finish_time(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    run = run_command(
        [sys.executable, "-c", "print('ok')"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    for _ in range(2):
        evidence = build_run_evidence(
            tmp_path, "add-discount", kind="test", expect="pass", result=run
        )
        write_run_evidence(tmp_path, "add-discount", evidence, run)
    records = read_evidence(tmp_path, "add-discount")
    assert len(records) == 2
    assert records[0]["finished_at"] <= records[1]["finished_at"]
    latest = latest_run(tmp_path, "add-discount", kind="test")
    assert latest is not None
    assert summarize_run(latest) is not None


def test_corrupt_evidence_fails_closed(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    evidence_dir = tmp_path / ".specter/local" / "features" / "add-discount" / "evidence"
    (evidence_dir / "20261201T080000Z-abcdef.json").write_text("{bad", encoding="utf-8")
    with pytest.raises(ConfigError):
        read_evidence(tmp_path, "add-discount")


def test_evidence_with_wrong_feature_fails_closed(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    run = run_command(
        [sys.executable, "-c", "print('ok')"],
        cwd=tmp_path,
        timeout_seconds=10,
        max_output_bytes=1000,
    )
    evidence = build_run_evidence(tmp_path, "add-discount", kind="test", expect="pass", result=run)
    evidence["feature"] = "other"
    evidence_dir = tmp_path / ".specter/local" / "features" / "add-discount" / "evidence"
    path = evidence_dir / f"{evidence['run_id']}.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(ConfigError):
        read_evidence(tmp_path, "add-discount")
