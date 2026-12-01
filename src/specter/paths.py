"""Project roots, feature paths, slug validation, and containment checks.

Feature state is sensitive: a crafted slug or symlink must never let the CLI
read or write outside the project's ``.specter/local/`` tree. Every path that the
CLI consumes or writes goes through the helpers in this module.
"""

from __future__ import annotations

import re
from pathlib import Path

from specter.errors import ConfigError, UsageError

SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
RUN_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
FEATURE_FILE_NAMES = frozenset({"brief.md", "design.md", "tasks.json", "state.json", "review.json"})
SUBDIR_NAMES = frozenset({"evidence", "runs"})

STATE_DIR = Path(".specter") / "local"
LEGACY_STATE_DIR = Path(".delivery")


def validate_slug(slug: str) -> str:
    """Validate a feature slug and return it unchanged."""

    if not isinstance(slug, str):
        raise UsageError("feature slug must be text")
    if not slug:
        raise UsageError("feature slug must not be empty")
    if len(slug) > 64:
        raise UsageError("feature slug must be at most 64 characters")
    if any(forbidden in slug for forbidden in ("\x00", "/", "\\", "..")):
        raise UsageError("feature slug must not contain NUL, '/', '\\', or '..': " + repr(slug))
    if slug.startswith("-"):
        raise UsageError("feature slug must not start with '-'")
    if not SLUG_PATTERN.fullmatch(slug):
        raise UsageError(
            "feature slug must match ^[a-z0-9][a-z0-9-]{0,63}$ "
            "(lowercase letters, digits, and inner hyphens)"
        )
    return slug


def validate_run_id(run_id: str) -> str:
    """Validate the generated run-id format, which is also a file name."""

    if not isinstance(run_id, str) or not RUN_ID_PATTERN.fullmatch(run_id):
        raise ConfigError(f"invalid run id: {run_id!r}")
    return run_id


def current_directory() -> Path:
    """Return the resolved current working directory."""

    return Path.cwd().resolve()


def find_project_root(start: Path | None = None) -> Path:
    """Find the nearest ancestor containing a ``.specter/local/`` directory."""

    base = (start or current_directory()).expanduser()
    if base.is_file():
        base = base.parent
    base = base.resolve()
    for candidate in (base, *base.parents):
        if (candidate / STATE_DIR).is_dir() or (candidate / LEGACY_STATE_DIR).is_dir():
            return candidate
    raise ConfigError(
        "no .specter/local/ directory found in this directory or its parents",
        hint="run 'specter init' in the project root first "
        "(or 'specter migrate' for a project still using .delivery/)",
    )


def find_init_root(start: Path | None = None) -> Path:
    """Return the directory where ``specter init`` should create state.

    Initializing a nested project inside an existing one is treated as a
    mistake; the message points at the outer project instead.
    """

    base = (start or current_directory()).expanduser()
    if base.is_file():
        base = base.parent
    base = base.resolve()
    state = base / STATE_DIR
    legacy = base / LEGACY_STATE_DIR
    for candidate in (state, legacy):
        if candidate.exists():
            if not candidate.is_dir():
                raise ConfigError(f"{candidate.name} exists but is not a directory: {candidate}")
            return base
    for parent in base.parents:
        if (parent / STATE_DIR).is_dir() or (parent / LEGACY_STATE_DIR).is_dir():
            raise ConfigError(
                f"this directory is already inside a specter project at {parent}",
                hint="run commands there, or remove its state directory to start "
                "a separate project",
            )
    return base


def state_dir(root: Path) -> Path:
    """Return the local-state directory for ``root``.

    New projects use ``.specter/local``. Projects created before the rename keep
    using ``.delivery`` until ``specter migrate`` (or ``specter init``) moves it,
    so an upgrade never strands existing state.
    """

    root = root.resolve()
    new = root / STATE_DIR
    if new.is_dir() or not (root / LEGACY_STATE_DIR).is_dir():
        return ensure_within(root, new, label=".specter/local")
    return ensure_within(root, root / LEGACY_STATE_DIR, label=".delivery")


def migrate_local_state(root: Path) -> dict[str, object]:
    """Move legacy ``.delivery/`` state to ``.specter/local/``.

    Returns a small summary for the CLI. Refuses to merge when both directories
    exist, because a half-merged state directory is worse than a clear error.
    """

    root = root.resolve()
    target = ensure_within(root, root / STATE_DIR, label=".specter/local")
    source = root / LEGACY_STATE_DIR
    summary: dict[str, object] = {
        "migrated": False,
        "source": display_path(source, root),
        "target": display_path(target, root),
    }
    if source.is_symlink():
        raise ConfigError(
            f"refusing to migrate a symlinked state directory: {source}",
            hint="replace the symlink with a real .delivery/ directory first",
        )
    if not source.exists():
        return summary
    if target.exists():
        raise ConfigError(
            f"both {source} and {target} exist; refusing to merge state",
            hint="inspect both directories, remove or rename the legacy one, "
            "then run 'specter migrate' again",
        )
    from specter.util import ensure_private_dir

    try:
        if not target.parent.exists():
            ensure_private_dir(target.parent)
        source.rename(target)
    except OSError as exc:
        raise ConfigError(f"could not migrate {source} to {target}: {exc}") from exc
    summary["migrated"] = True
    return summary


def features_dir(root: Path) -> Path:
    """Return the resolved features directory for ``root``."""

    root = root.resolve()
    return ensure_within(root, state_dir(root) / "features", label="features directory")


def ensure_within(base: Path, candidate: Path, *, label: str = "path") -> Path:
    """Resolve ``candidate`` and require it to live under ``base``.

    Resolution follows symlinks, so a link that points outside ``base`` is
    rejected by this check.
    """

    base_resolved = Path(base).resolve()
    candidate_resolved = Path(candidate).resolve(strict=False)
    try:
        candidate_resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise ConfigError(
            f"{label} escapes the project root: {candidate} resolves to {candidate_resolved}"
        ) from exc
    return candidate_resolved


def feature_dir(root: Path, slug: str, *, must_exist: bool = True) -> Path:
    """Return the feature directory, validating the slug and containment."""

    validate_slug(slug)
    root = root.resolve()
    features = features_dir(root)
    candidate = features / slug
    resolved = ensure_within(features, candidate, label=f"feature {slug!r}")
    if candidate.is_symlink():
        raise ConfigError(f"feature directory must not be a symlink: {candidate}")
    if must_exist and not candidate.is_dir():
        raise ConfigError(
            f"feature not found: {slug}",
            hint="run 'specter status' to list features",
        )
    return resolved


def feature_file(root: Path, slug: str, name: str) -> Path:
    """Return a path to a known file inside a feature directory.

    The resolved path must stay inside the feature directory, which is stricter
    than staying inside the project root.
    """

    if name not in FEATURE_FILE_NAMES:
        raise ConfigError(f"unknown feature file: {name!r}")
    root = root.resolve()
    directory = feature_dir(root, slug)
    candidate = directory / name
    ensure_within(directory, candidate, label=f"{slug}/{name}")
    return candidate


def feature_subdir(root: Path, slug: str, name: str) -> Path:
    """Return a path to a known subdirectory inside a feature directory."""

    if name not in SUBDIR_NAMES:
        raise ConfigError(f"unknown feature directory: {name!r}")
    root = root.resolve()
    directory = feature_dir(root, slug)
    candidate = directory / name
    ensure_within(directory, candidate, label=f"{slug}/{name}")
    return candidate


def ensure_feature_subdir(root: Path, slug: str, name: str) -> Path:
    """Create (if needed) and return a private feature subdirectory."""

    path = feature_subdir(root, slug, name)
    path.mkdir(parents=False, exist_ok=True)
    if not path.is_dir():
        raise ConfigError(f"expected a directory: {path}")
    from specter.util import ensure_private_dir

    ensure_private_dir(path)
    return path


def reject_symlink(path: Path, *, label: str) -> None:
    """Reject a symlinked state-bearing file.

    Containment already stops escapes; this additionally keeps state files
    from being redirected to another in-project file.
    """

    if path.is_symlink():
        raise ConfigError(f"{label} must not be a symlink: {path}")


def reject_hardlink(path: Path, *, label: str) -> None:
    """Reject a state-bearing file with multiple hard links.

    Atomic writes would replace the directory entry without propagating to the
    other link, but reads could still observe content created elsewhere. For
    v0.1 such files are treated as tampering.
    """

    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return
    if metadata.st_nlink > 1:
        raise ConfigError(f"{label} has {metadata.st_nlink} hard links; refusing to use it: {path}")


def display_path(path: Path, root: Path) -> str:
    """Return a path relative to the project root, using forward slashes."""

    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


def is_within(base: Path, candidate: Path) -> bool:
    """Return true when ``candidate`` resolves under ``base``."""

    try:
        Path(candidate).resolve(strict=False).relative_to(Path(base).resolve())
    except ValueError:
        return False
    return True
