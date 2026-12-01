"""Configuration loading, defaults, and ``specter init`` behaviour."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from specter.config import load_config, parse_config
from specter.errors import ConfigError
from tests.support import assert_code, init_project, run_cli


def test_init_creates_expected_tree(tmp_path: Path) -> None:
    payload = init_project(tmp_path, "sample")
    assert payload["config_created"] is True
    assert payload["rules_created"] is True
    delivery = tmp_path / ".specter/local"
    assert (delivery / "config.json").is_file()
    assert (delivery / "rules.md").is_file()
    assert (delivery / "features").is_dir()
    config = json.loads((delivery / "config.json").read_text(encoding="utf-8"))
    assert config == {
        "schema_version": 1,
        "project": {"name": "sample", "language": "python"},
        "commands": {"test": ["pytest", "-q"], "lint": ["ruff", "check", "."]},
        "limits": {"command_timeout_seconds": 600, "max_output_bytes": 200000},
    }


def test_init_is_idempotent_and_preserves_user_files(tmp_path: Path) -> None:
    init_project(tmp_path, "first-name")
    config_path = tmp_path / ".specter/local" / "config.json"
    rules_path = tmp_path / ".specter/local" / "rules.md"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["project"]["name"] = "customized"
    config["commands"]["test"] = ["custom-test"]
    config_path.write_text(json.dumps(config), encoding="utf-8")
    rules_path.write_text("my rules\n", encoding="utf-8")

    second = init_project(tmp_path, "second-name")
    assert second["config_created"] is False
    assert second["rules_created"] is False
    config_after = json.loads(config_path.read_text(encoding="utf-8"))
    assert config_after["project"]["name"] == "customized"
    assert config_after["commands"]["test"] == ["custom-test"]
    assert rules_path.read_text(encoding="utf-8") == "my rules\n"


def test_init_works_in_an_existing_git_repository(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    init_project(tmp_path)
    assert (tmp_path / ".specter/local" / "config.json").is_file()


def test_init_refuses_to_nest_inside_another_project(tmp_path: Path) -> None:
    init_project(tmp_path)
    nested = tmp_path / "packages" / "child"
    nested.mkdir(parents=True)
    result = assert_code(run_cli(nested, "init"), 2)
    assert "already inside a specter project" in result.stderr


def test_missing_config_is_a_config_error(tmp_path: Path) -> None:
    init_project(tmp_path)
    (tmp_path / ".specter/local" / "config.json").unlink()
    result = assert_code(run_cli(tmp_path, "status"), 2)
    assert "not initialized" in result.stderr


def test_corrupt_config_fails_closed(tmp_path: Path) -> None:
    init_project(tmp_path)
    (tmp_path / ".specter/local" / "config.json").write_text("{not json", encoding="utf-8")
    result = assert_code(run_cli(tmp_path, "status"), 2)
    assert "not valid JSON" in result.stderr
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_parse_config_defaults_limits() -> None:
    config = parse_config(
        {
            "schema_version": 1,
            "project": {"name": "x", "language": "python"},
            "commands": {"test": ["pytest"]},
        }
    )
    assert config.timeout_seconds == 600
    assert config.max_output_bytes == 200000
    assert config.lint_command is None


def test_parse_config_empty_lint_means_disabled() -> None:
    config = parse_config(
        {
            "schema_version": 1,
            "project": {"name": "x", "language": "python"},
            "commands": {"test": ["pytest"], "lint": []},
        }
    )
    assert config.lint_command is None


@pytest.mark.parametrize(
    "mutator",
    [
        lambda data: data.pop("schema_version"),
        lambda data: data.update(schema_version=2),
        lambda data: data.update(schema_version=True),
        lambda data: data.update(project=[]),
        lambda data: data.update(commands={}),
        lambda data: data["commands"].update(test=[]),
        lambda data: data["commands"].update(test=[1]),
        lambda data: data["commands"].update(lint="ruff"),
        lambda data: data.update(limits={"command_timeout_seconds": 0}),
        lambda data: data.update(limits={"max_output_bytes": -1}),
    ],
)
def test_invalid_configs_are_rejected(mutator: Any) -> None:
    data: dict[str, Any] = {
        "schema_version": 1,
        "project": {"name": "x", "language": "python"},
        "commands": {"test": ["pytest"], "lint": ["ruff", "check", "."]},
        "limits": {"command_timeout_seconds": 10, "max_output_bytes": 100},
    }
    mutator(data)
    with pytest.raises(ConfigError):
        parse_config(data)
