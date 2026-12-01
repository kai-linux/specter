"""Loading, validating, and creating ``.specter/local/config.json``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from specter.errors import ConfigError
from specter.paths import ensure_within, reject_hardlink, reject_symlink, state_dir
from specter.util import atomic_write_text, read_json, write_json

SCHEMA_VERSION = 1
DEFAULT_TIMEOUT_SECONDS = 600
DEFAULT_MAX_OUTPUT_BYTES = 200_000
DEFAULT_TEST_COMMAND = ("pytest", "-q")
DEFAULT_LINT_COMMAND = ("ruff", "check", ".")

RULES_TEMPLATE = """# Specter rules

This directory is managed by the `specter` CLI. Read these rules before
working on a feature.

## Stages and gates

1. A feature starts in `draft`. Fill in `brief.md`, then run
   `specter check brief <slug>`.
2. Fill in `design.md` and `tasks.json`, then run
   `specter check plan <slug>`.
3. A human must run `specter approve <slug> --gate design --by <name>` and
   `specter approve <slug> --gate build --by <name>`. Agents never approve.
4. Run `specter build start <slug> --by <name>` to enter `building`.
5. For each task, record a failing test run before the implementation and a
   passing test run afterwards. Then mark the task done.
6. Write `review.json` from an independent review and run
   `specter verify <slug>`.

## Evidence

- Every command run is recorded under `evidence/` and `runs/` with its argv,
  exit code, timestamps, and output hashes.
- Command output is truncated at the configured limit and common secret
  patterns are redacted before anything is written.
- Never edit evidence or run logs by hand.

## Boundaries

- `specter` does not call a model, the network, or git.
- `specter` does not commit, push, or open pull requests.
- Code changes are the job of the developer or agent, not the CLI.
"""


@dataclass(frozen=True)
class Config:
    """Validated project configuration."""

    schema_version: int
    project_name: str
    language: str
    test_command: tuple[str, ...]
    lint_command: tuple[str, ...] | None
    timeout_seconds: int
    max_output_bytes: int


def config_path(root: Path) -> Path:
    """Return the container-checked config path."""

    path = state_dir(root) / "config.json"
    ensure_within(Path(root).resolve(), path, label="config path")
    return path


def load_config(root: Path) -> Config:
    """Load and validate the project configuration."""

    path = config_path(root)
    if not path.exists():
        raise ConfigError(
            f"project is not initialized: {path} is missing",
            hint="run 'specter init' in the project root",
        )
    reject_symlink(path, label="config.json")
    reject_hardlink(path, label="config.json")
    data = read_json(path, label="config.json")
    return parse_config(data)


def parse_config(data: Any) -> Config:
    """Validate a decoded config document and return a typed value."""

    if not isinstance(data, dict):
        raise ConfigError("config.json must contain a JSON object")
    schema_version = data.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        raise ConfigError(
            f"config.json schema_version must be the integer {SCHEMA_VERSION}, "
            f"got {schema_version!r}"
        )

    project = data.get("project")
    if not isinstance(project, dict):
        raise ConfigError("config.json project must be an object")
    project_name = _non_empty_string(project.get("name"), "config.json project.name")
    language = _non_empty_string(project.get("language"), "config.json project.language")

    commands = data.get("commands")
    if not isinstance(commands, dict):
        raise ConfigError("config.json commands must be an object")
    test_command = _command(commands.get("test"), "config.json commands.test", required=True)
    lint_command = _command(commands.get("lint"), "config.json commands.lint", required=False)
    assert test_command is not None  # required=True either raises or returns a tuple

    limits = data.get("limits", {})
    if not isinstance(limits, dict):
        raise ConfigError("config.json limits must be an object")
    timeout_seconds = _positive_int(
        limits.get("command_timeout_seconds", DEFAULT_TIMEOUT_SECONDS),
        "config.json limits.command_timeout_seconds",
    )
    max_output_bytes = _positive_int(
        limits.get("max_output_bytes", DEFAULT_MAX_OUTPUT_BYTES),
        "config.json limits.max_output_bytes",
    )

    return Config(
        schema_version=SCHEMA_VERSION,
        project_name=project_name,
        language=language,
        test_command=test_command,
        lint_command=lint_command,
        timeout_seconds=timeout_seconds,
        max_output_bytes=max_output_bytes,
    )


def default_config_data(project_name: str) -> dict[str, Any]:
    """Return the config written by ``specter init``."""

    return {
        "schema_version": SCHEMA_VERSION,
        "project": {
            "name": validate_project_name(project_name),
            "language": "python",
        },
        "commands": {
            "test": list(DEFAULT_TEST_COMMAND),
            "lint": list(DEFAULT_LINT_COMMAND),
        },
        "limits": {
            "command_timeout_seconds": DEFAULT_TIMEOUT_SECONDS,
            "max_output_bytes": DEFAULT_MAX_OUTPUT_BYTES,
        },
    }


def init_config(root: Path, project_name: str) -> tuple[Config, bool]:
    """Create the config when absent, preserving an existing valid config.

    Returns ``(config, created)``. An existing but invalid config is an error;
    ``init`` never overwrites user configuration.
    """

    directory = state_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    path = config_path(root)
    if path.exists():
        return load_config(root), False
    write_json(path, default_config_data(project_name))
    return load_config(root), True


def write_rules(root: Path) -> bool:
    """Write ``.specter/local/rules.md`` when it does not exist.

    Existing rules are preserved so local tailoring survives repeated ``init``
    calls. Returns true when the file was created.
    """

    path = state_dir(root) / "rules.md"
    ensure_within(Path(root).resolve(), path, label="rules path")
    if path.exists():
        if not path.is_file():
            raise ConfigError(f"rules.md exists but is not a file: {path}")
        return False
    atomic_write_text(path, RULES_TEMPLATE)
    return True


def validate_project_name(value: str) -> str:
    """Validate a human-readable project name."""

    if not isinstance(value, str):
        raise ConfigError("project name must be text")
    name = value.strip()
    if not name:
        raise ConfigError("project name must not be empty")
    if len(name) > 100:
        raise ConfigError("project name must be at most 100 characters")
    if any(ord(character) < 32 for character in name):
        raise ConfigError("project name must not contain control characters")
    return name


def _non_empty_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field} must be a non-empty string")
    if any(ord(character) < 32 for character in value):
        raise ConfigError(f"{field} must not contain control characters")
    return value.strip()


def _command(value: object, field: str, *, required: bool) -> tuple[str, ...] | None:
    if value is None:
        if required:
            raise ConfigError(f"{field} is required")
        return None
    if not isinstance(value, list):
        raise ConfigError(f"{field} must be an array of strings")
    if not value:
        if required:
            raise ConfigError(f"{field} must not be empty")
        return None
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item:
            raise ConfigError(f"{field}[{index}] must be a non-empty string")
        if "\x00" in item:
            raise ConfigError(f"{field}[{index}] must not contain NUL")
        items.append(item)
    return tuple(items)


def _positive_int(value: object, field: str) -> int:
    if type(value) is not int or value <= 0:
        raise ConfigError(f"{field} must be a positive integer")
    return value
