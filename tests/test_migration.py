"""Legacy ``.delivery/`` state and the move to ``.specter/local/``."""

from __future__ import annotations

from pathlib import Path

from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    run_cli,
)


def make_legacy(tmp_path: Path) -> Path:
    """Initialize a project, then move its state to the legacy location."""

    init_project(tmp_path)
    new_feature(tmp_path)
    legacy = tmp_path / ".delivery"
    (tmp_path / ".specter" / "local").rename(legacy)
    return legacy


def test_legacy_state_is_read_without_migrating(tmp_path: Path) -> None:
    legacy = make_legacy(tmp_path)

    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))

    assert payload["stage"] == "draft"
    assert not (tmp_path / ".specter" / "local").exists()
    assert (legacy / "config.json").is_file()


def test_writes_stay_in_legacy_state_until_migrated(tmp_path: Path) -> None:
    legacy = make_legacy(tmp_path)

    new_feature(tmp_path, "second", title="Second feature")

    assert (legacy / "features" / "second" / "brief.md").is_file()
    assert not (tmp_path / ".specter" / "local").exists()


def test_migrate_moves_legacy_state(tmp_path: Path) -> None:
    legacy = make_legacy(tmp_path)

    payload = json_stdout(assert_ok(run_cli(tmp_path, "migrate", "--json")))

    assert payload["migrated"] is True
    assert payload["from"] == ".delivery"
    assert payload["to"] == ".specter/local"
    assert not legacy.exists()
    assert (tmp_path / ".specter" / "local" / "config.json").is_file()
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "draft"


def test_migrate_works_from_a_subdirectory(tmp_path: Path) -> None:
    make_legacy(tmp_path)
    nested = tmp_path / "src" / "package"
    nested.mkdir(parents=True)

    payload = json_stdout(assert_ok(run_cli(nested, "migrate", "--json")))

    assert payload["migrated"] is True
    assert (tmp_path / ".specter" / "local" / "config.json").is_file()


def test_migrate_is_a_noop_without_legacy_state(tmp_path: Path) -> None:
    init_project(tmp_path)

    payload = json_stdout(assert_ok(run_cli(tmp_path, "migrate", "--json")))

    assert payload["migrated"] is False
    assert payload["from"] == ".delivery"


def test_init_migrates_legacy_state(tmp_path: Path) -> None:
    make_legacy(tmp_path)

    payload = json_stdout(assert_ok(run_cli(tmp_path, "init", "--json")))

    assert payload["migrated"] is True
    assert payload["state_dir"] == ".specter/local"
    assert (tmp_path / ".specter" / "local" / "config.json").is_file()


def test_migrate_refuses_to_merge_two_state_directories(tmp_path: Path) -> None:
    init_project(tmp_path)
    legacy = tmp_path / ".delivery"
    legacy.mkdir()

    result = assert_code(run_cli(tmp_path, "migrate"), 2)

    assert "refusing to merge" in result.stderr
    assert legacy.is_dir()
    assert (tmp_path / ".specter" / "local" / "config.json").is_file()
