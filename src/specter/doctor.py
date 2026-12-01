"""Read-only diagnostics for configuration, paths, state, and artifacts."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any

from specter.config import config_path, load_config
from specter.errors import CheckFailed, ConfigError
from specter.evidence import read_evidence
from specter.paths import (
    FEATURE_FILE_NAMES,
    LEGACY_STATE_DIR,
    SLUG_PATTERN,
    feature_dir,
    features_dir,
    state_dir,
)
from specter.review import inspect_review
from specter.state import load_state
from specter.tasks import load_tasks


def doctor_root(start: Path) -> Path:
    """Return the project root for doctor, or the current directory."""

    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".specter" / "local").is_dir() or (candidate / LEGACY_STATE_DIR).is_dir():
            return candidate
    return current


def diagnose(root: Path) -> list[dict[str, Any]]:
    """Return check records without modifying anything."""

    checks: list[dict[str, Any]] = []
    state = state_dir(root)
    if not state.is_dir():
        checks.append(
            _check(
                "project",
                "error",
                f"no .specter/local/ directory at {root}; run 'specter init'",
            )
        )
        return checks
    checks.append(_check("project", "ok", f"project root: {root}"))
    legacy = root / LEGACY_STATE_DIR
    if legacy.is_dir():
        checks.append(
            _check(
                "legacy_state",
                "warning",
                f"legacy .delivery/ directory found at {legacy}; run 'specter migrate'",
            )
        )
    checks.append(_permission_check(state, "state_dir", is_dir=True))
    checks.append(_permission_check(config_path(root), "config_permissions", is_dir=False))

    config: Any = None
    try:
        config = load_config(root)
    except ConfigError as exc:
        checks.append(_check("config", "error", exc.message))
    else:
        checks.append(
            _check(
                "config",
                "ok",
                f"config valid: {config.project_name} ({config.language})",
            )
        )

    features = features_dir(root)
    if not features.is_dir():
        checks.append(_check("features_dir", "error", f"missing features directory: {features}"))
        return checks
    checks.append(_permission_check(features, "features_dir", is_dir=True))

    try:
        children = sorted(child for child in features.iterdir() if child.is_dir())
    except OSError as exc:
        checks.append(_check("features_dir", "error", f"could not list features: {exc}"))
        return checks

    for child in children:
        if child.name.startswith("."):
            continue
        slug = child.name
        if not SLUG_PATTERN.fullmatch(slug):
            checks.append(
                _check(f"feature:{slug}", "error", "directory name is not a valid feature slug")
            )
            continue
        _diagnose_feature(root, slug, checks)
    if not children:
        checks.append(_check("features", "ok", "no features yet"))
    return checks


def has_errors(checks: list[dict[str, Any]]) -> bool:
    return any(check["status"] == "error" for check in checks)


def _diagnose_feature(root: Path, slug: str, checks: list[dict[str, Any]]) -> None:
    prefix = f"feature:{slug}"
    try:
        directory = feature_dir(root, slug)
    except ConfigError as exc:
        checks.append(_check(prefix, "error", exc.message))
        return
    checks.append(_permission_check(directory, prefix, is_dir=True))

    state: Any = None
    try:
        state = load_state(root, slug)
    except ConfigError as exc:
        checks.append(_check(f"{prefix}:state", "error", exc.message))
    else:
        checks.append(_check(f"{prefix}:state", "ok", f"stage: {state.stage}"))

    stage = state.stage if state is not None else None
    try:
        document = load_tasks(root, slug)
    except CheckFailed as exc:
        status = "warning" if stage in {"draft", "specified"} else "error"
        checks.append(_check(f"{prefix}:tasks", status, exc.message))
    except ConfigError as exc:
        checks.append(_check(f"{prefix}:tasks", "error", exc.message))
    else:
        checks.append(
            _check(
                f"{prefix}:tasks",
                "ok",
                f"tasks valid: {len(document.tasks)} total",
            )
        )

    review = inspect_review(root, slug)
    if review.present:
        if review.valid:
            checks.append(
                _check(
                    f"{prefix}:review",
                    "ok",
                    f"review valid: {len(review.findings)} findings, "
                    f"{len(review.blockers)} blockers",
                )
            )
        else:
            checks.append(
                _check(
                    f"{prefix}:review",
                    "error",
                    "review invalid: " + (review.issues[0] if review.issues else "unknown problem"),
                )
            )
    else:
        checks.append(_check(f"{prefix}:review", "warning", "review.json is not written yet"))

    try:
        records = read_evidence(root, slug)
    except ConfigError as exc:
        checks.append(_check(f"{prefix}:evidence", "error", exc.message))
    else:
        checks.append(_check(f"{prefix}:evidence", "ok", f"{len(records)} evidence records"))

    for name in FEATURE_FILE_NAMES:
        path = directory / name
        if not path.exists() and not path.is_symlink():
            continue
        try:
            path.resolve(strict=False).relative_to(directory.resolve())
        except ValueError:
            checks.append(
                _check(f"{prefix}:path", "error", f"{name} escapes the feature directory")
            )
        else:
            checks.append(_permission_check(path, f"{prefix}:{name}", is_dir=False))

    for name in ("evidence", "runs"):
        path = directory / name
        if path.exists():
            checks.append(_permission_check(path, f"{prefix}:{name}", is_dir=True))


def _check(identifier: str, status: str, detail: str) -> dict[str, Any]:
    return {"check": identifier, "status": status, "detail": detail}


def _permission_check(path: Path, identifier: str, *, is_dir: bool) -> dict[str, Any]:
    if os.name == "nt":
        return _check(identifier, "ok", "permission check not applicable on Windows")
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        return _check(identifier, "error", f"could not stat {path}: {exc}")
    if mode & 0o077:
        return _check(
            identifier,
            "warning",
            f"{path.name} permissions are {oct(mode)}; expected owner-only "
            f"({oct(0o700 if is_dir else 0o600)})",
        )
    return _check(identifier, "ok", f"{path.name} permissions are owner-only")
