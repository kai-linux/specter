"""Small, dependency-free helpers shared by the specter modules.

The helpers here deliberately keep all filesystem writes atomic and all
timestamps in UTC ISO 8601 form. Nothing in this module talks to the network
or to git.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from specter.errors import ConfigError

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def utc_now() -> str:
    """Return the current UTC time as ``YYYY-MM-DDTHH:MM:SS.ffffffZ``."""

    return datetime.now(UTC).strftime(TIMESTAMP_FORMAT)


def parse_timestamp(value: str, *, field: str = "timestamp") -> datetime:
    """Parse an ISO 8601 timestamp and normalize it to UTC.

    Naive timestamps are rejected because they make ordering ambiguous across
    machines.
    """

    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field} must be a non-empty ISO 8601 timestamp")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ConfigError(f"{field} is not a valid ISO 8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ConfigError(f"{field} must include a timezone: {value!r}")
    return parsed.astimezone(UTC)


def next_timestamp(previous: str | None = None) -> str:
    """Return a UTC timestamp strictly later than ``previous``.

    Wall clocks can move backwards. Clamping to one microsecond after the
    previous value keeps ordering monotonic for state transitions.
    """

    current = datetime.now(UTC)
    if previous:
        prior = parse_timestamp(previous, field="previous timestamp")
        if current <= prior:
            current = prior + timedelta(microseconds=1)
    return current.strftime(TIMESTAMP_FORMAT)


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hex SHA-256 digest of ``data``."""

    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Return the SHA-256 digest of UTF-8 encoded ``text``."""

    return sha256_bytes(text.encode("utf-8"))


def read_json(path: Path, *, label: str) -> Any:
    """Read a JSON document with contextual error messages."""

    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"{label} not found: {path}") from exc
    except OSError as exc:
        raise ConfigError(f"could not read {label} at {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"{label} is not valid JSON ({path}, line {exc.lineno}, column {exc.colno}): {exc.msg}"
        ) from exc


def write_json(path: Path, data: Any, *, mode: int = 0o600) -> None:
    """Serialize ``data`` as pretty JSON and write it atomically."""

    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    atomic_write_text(path, text, mode=mode)


def atomic_write_text(path: Path, text: str, *, mode: int = 0o600) -> None:
    """Atomically replace ``path`` with UTF-8 ``text``.

    The temporary file lives in the target directory so ``os.replace`` stays on
    one filesystem. The file is fsynced before the replace, and the directory is
    fsynced afterwards where the platform supports it. On failure the temporary
    file is removed and the old content is left untouched.
    """

    path = Path(path)
    parent = path.parent
    if not parent.is_dir():
        raise ConfigError(f"parent directory does not exist: {parent}")
    fd, temporary_name = tempfile.mkstemp(
        dir=parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod_best_effort(temporary, mode)
        os.replace(temporary, path)
        _fsync_dir(parent)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


def ensure_private_dir(path: Path) -> None:
    """Create a directory (and parents) and make it owner-only on POSIX."""

    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        raise ConfigError(f"expected a directory: {path}")
    _chmod_best_effort(path, 0o700)


def _chmod_best_effort(path: Path, mode: int) -> None:
    # Windows and some filesystems do not implement POSIX modes.
    with contextlib.suppress(OSError):
        os.chmod(path, mode)


def _fsync_dir(directory: Path) -> None:
    if os.name == "nt":
        return
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def is_timestamp(value: object) -> TypeGuard[str]:
    """Return true when ``value`` parses as a timezone-aware timestamp."""

    if not isinstance(value, str):
        return False
    try:
        parse_timestamp(value)
    except ConfigError:
        return False
    return True


def require_actor(value: object, *, field: str = "actor") -> str:
    """Validate and normalize a human actor name."""

    if not isinstance(value, str):
        raise ConfigError(f"{field} must be a string")
    actor = value.strip()
    if not actor:
        raise ConfigError(f"{field} must not be empty")
    if len(actor) > 100:
        raise ConfigError(f"{field} must be at most 100 characters")
    if any(ord(character) < 32 for character in actor):
        raise ConfigError(f"{field} must not contain control characters")
    return actor
