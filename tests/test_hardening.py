"""Hardening: fuzzed slugs, symlinks, hardlinks, permissions, sandbox edges."""

from __future__ import annotations

import json
import os
import random
import shutil
import string
import sys
from pathlib import Path

import pytest

from specter.errors import UsageError
from specter.paths import validate_slug
from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    new_feature,
    run_cli,
    write_brief,
)


def test_fuzzed_slugs_are_always_either_rejected_or_safe() -> None:
    random_source = random.Random(20261201)
    alphabet = string.ascii_letters + string.digits + "-_/\\..\x00 <>" + "\u00e4"
    for _ in range(300):
        candidate = "".join(
            random_source.choice(alphabet) for _ in range(random_source.randint(0, 80))
        )
        try:
            result = validate_slug(candidate)
        except UsageError:
            continue
        assert result == candidate
        assert not any(character in result for character in ("/", "\\", "\x00"))
        assert result == result.lower()
        assert 0 < len(result) <= 64


@pytest.mark.skipif(os.name == "nt", reason="symlinks require privileges on Windows")
def test_symlinked_artifact_cannot_be_read(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    secret = tmp_path / "outside.md"
    secret.write_text("outside content", encoding="utf-8")
    brief = tmp_path / ".specter/local" / "features" / "add-discount" / "brief.md"
    brief.unlink()
    brief.symlink_to(secret)
    result = assert_code(run_cli(tmp_path, "check", "brief", "add-discount"), 2)
    assert "escape" in result.stderr or "symlink" in result.stderr


def test_hardlinked_state_is_rejected(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    feature = tmp_path / ".specter/local" / "features" / "add-discount"
    outside = tmp_path / "outside-state.json"
    outside.write_text("{}", encoding="utf-8")
    state = feature / "state.json"
    try:
        state.unlink()
        os.link(outside, state)
    except OSError:
        pytest.skip("hard links are not supported on this filesystem")
    result = assert_code(run_cli(tmp_path, "status", "add-discount"), 2)
    assert "hard link" in result.stderr


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_read_only_state_directory_returns_clean_error(tmp_path: Path) -> None:
    init_project(tmp_path)
    delivery = tmp_path / ".specter/local"
    features = delivery / "features"
    shutil.rmtree(features)
    delivery_mode = delivery.stat().st_mode
    delivery.chmod(0o500)
    try:
        result = assert_code(
            run_cli(tmp_path, "new", "blocked-write", "--title", "Blocked write"), 2
        )
        assert "error:" in result.stderr
    finally:
        delivery.chmod(delivery_mode)


def test_cwd_escape_is_rejected(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = run_cli(
        tmp_path,
        "run",
        "add-discount",
        "--kind",
        "test",
        "--expect",
        "pass",
        "--cwd",
        tmp_path.parent,
        "--",
        sys.executable,
        "-c",
        "print('no')",
    )
    assert result.returncode == 2


def test_state_file_cannot_contain_unknown_stage(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    state = tmp_path / ".specter/local" / "features" / "add-discount" / "state.json"
    data = json.loads(state.read_text(encoding="utf-8"))
    data["stage"] = "teleported"
    state.write_text(json.dumps(data), encoding="utf-8")
    result = assert_code(run_cli(tmp_path, "status", "add-discount"), 2)
    assert "unknown stage" in result.stderr


def test_valid_brief_but_missing_file_reports_config_error(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    (tmp_path / ".specter/local" / "features" / "add-discount" / "brief.md").unlink()
    result = assert_code(run_cli(tmp_path, "check", "brief", "add-discount"), 2)
    assert "missing" in result.stderr


def test_status_does_not_create_state_files(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    before = sorted(
        path.relative_to(tmp_path).as_posix()
        for path in tmp_path.rglob("*")
        if ".specter" not in path.relative_to(tmp_path).parts
    )
    assert_ok(run_cli(tmp_path, "status", "add-discount"))
    after = sorted(
        path.relative_to(tmp_path).as_posix()
        for path in tmp_path.rglob("*")
        if ".specter" not in path.relative_to(tmp_path).parts
    )
    assert before == after
