"""``specter doctor`` diagnostics and read-only behaviour."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    run_cli,
)


def test_doctor_without_project_reports_error(tmp_path: Path) -> None:
    result = assert_code(run_cli(tmp_path, "doctor", "--json"), 1)
    payload = json_stdout(result)
    assert payload["ok"] is False
    assert any(check["status"] == "error" for check in payload["checks"])


def test_doctor_healthy_project(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, "demo", title="Demo")
    payload = json_stdout(assert_ok(run_cli(tmp_path, "doctor", "--json")))
    assert payload["ok"] is True
    assert not any(check["status"] == "error" for check in payload["checks"])
    assert any("tasks" in check["check"] for check in payload["checks"])


def test_doctor_finds_project_from_subdirectory(tmp_path: Path) -> None:
    init_project(tmp_path)
    nested = tmp_path / "src" / "package"
    nested.mkdir(parents=True)
    payload = json_stdout(assert_ok(run_cli(nested, "doctor", "--json")))
    assert Path(payload["root"]).resolve() == tmp_path.resolve()


def test_doctor_reports_corrupt_state(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, "demo", title="Demo")
    state = tmp_path / ".specter/local" / "features" / "demo" / "state.json"
    state.write_text("{broken", encoding="utf-8")
    result = assert_code(run_cli(tmp_path, "doctor", "--json"), 1)
    payload = json_stdout(result)
    assert any(check["status"] == "error" for check in payload["checks"])


def test_doctor_reports_invalid_review(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, "demo", title="Demo")
    review = tmp_path / ".specter/local" / "features" / "demo" / "review.json"
    review.write_text(
        json.dumps({"schema_version": 1, "feature": "wrong", "reviewer": "x", "findings": []}),
        encoding="utf-8",
    )
    result = assert_code(run_cli(tmp_path, "doctor", "--json"), 1)
    payload = json_stdout(result)
    assert any(
        "review" in check["check"] and check["status"] == "error" for check in payload["checks"]
    )


def test_doctor_warns_about_legacy_state(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, "demo", title="Demo")
    (tmp_path / ".specter" / "local").rename(tmp_path / ".delivery")

    payload = json_stdout(assert_ok(run_cli(tmp_path, "doctor", "--json")))

    assert any(
        check["check"] == "legacy_state" and check["status"] == "warning"
        for check in payload["checks"]
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_doctor_warns_about_loose_permissions(tmp_path: Path) -> None:
    init_project(tmp_path)
    config = tmp_path / ".specter/local" / "config.json"
    config.chmod(0o644)
    payload = json_stdout(assert_ok(run_cli(tmp_path, "doctor", "--json")))
    assert any(check["status"] == "warning" for check in payload["checks"])


def test_doctor_does_not_modify_files(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, "demo", title="Demo")

    def snapshot() -> dict[str, bytes]:
        root = tmp_path.resolve()
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }

    before = snapshot()
    assert_ok(run_cli(tmp_path, "doctor"))
    assert snapshot() == before
