"""Path containment, slug validation, atomic writes, and permissions."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from specter import util
from specter.errors import ConfigError, UsageError
from specter.paths import (
    display_path,
    ensure_within,
    feature_dir,
    feature_file,
    validate_run_id,
    validate_slug,
)
from tests.support import init_project


@pytest.mark.parametrize(
    "slug",
    [
        "",
        "-leading",
        "Upper",
        "with space",
        "with/slash",
        "with\\backslash",
        "..",
        "a..b",
        "nul\x00byte",
        "a" * 65,
        "_underscore",
        "/tmp/escape",
        "C:\\escape",
        "~/escape",
    ],
)
def test_invalid_slugs_are_rejected(slug: str) -> None:
    with pytest.raises(UsageError):
        validate_slug(slug)


@pytest.mark.parametrize("slug", ["a", "add-discount", "t1", "0", "a" * 64])
def test_valid_slugs_are_accepted(slug: str) -> None:
    assert validate_slug(slug) == slug


def test_validate_run_id() -> None:
    assert validate_run_id("20261201T080000Z-a1b2c3") == "20261201T080000Z-a1b2c3"
    for bad in ("../x", "20261201T080000Z", "20261201T080000Z-ABCDEF"):
        with pytest.raises(ConfigError):
            validate_run_id(bad)


def test_ensure_within_rejects_parent_escape(tmp_path: Path) -> None:
    base = tmp_path / "project"
    base.mkdir()
    with pytest.raises(ConfigError):
        ensure_within(base, base / ".." / "outside", label="test path")


@pytest.mark.skipif(os.name == "nt", reason="symlinks require privileges on Windows")
def test_symlinked_feature_directory_escape_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "project"
    features = root / ".specter/local" / "features"
    features.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (features / "evil").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ConfigError):
        feature_dir(root, "evil")


@pytest.mark.skipif(os.name == "nt", reason="symlinks require privileges on Windows")
def test_symlinked_artifact_escape_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "project"
    feature = root / ".specter/local" / "features" / "demo"
    feature.mkdir(parents=True)
    outside = tmp_path / "secret.md"
    outside.write_text("secret", encoding="utf-8")
    (feature / "brief.md").symlink_to(outside)
    with pytest.raises(ConfigError):
        feature_file(root, "demo", "brief.md")


def test_display_path(tmp_path: Path) -> None:
    root = tmp_path
    nested = root / "a" / "b.txt"
    assert display_path(nested, root) == "a/b.txt"


def test_atomic_write_failure_preserves_old_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "state.json"
    target.write_text("old", encoding="utf-8")

    def fail_replace(source: object, destination: object) -> None:
        raise OSError("simulated disk full")

    monkeypatch.setattr(util.os, "replace", fail_replace)
    with pytest.raises(OSError):
        util.atomic_write_text(target, "new")
    assert target.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.glob(".state.json.*.tmp")) == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_init_creates_owner_only_permissions(tmp_path: Path) -> None:
    init_project(tmp_path)
    delivery = tmp_path / ".specter/local"
    assert stat.S_IMODE(delivery.stat().st_mode) == 0o700
    assert stat.S_IMODE((delivery / "config.json").stat().st_mode) == 0o600
    assert stat.S_IMODE((delivery / "rules.md").stat().st_mode) == 0o600
    assert stat.S_IMODE((delivery / "features").stat().st_mode) == 0o700
