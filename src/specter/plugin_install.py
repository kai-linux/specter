"""Install the bundled Opencode skills, agents, and templates into a project.

This is the only specter command that writes outside ``.specter/local/``. It is
strictly opt-in, refuses to overwrite files by default, and never edits
``opencode.json``; Opencode discovers ``.opencode/skills`` and
``.opencode/agents`` automatically, and the bundled templates are available
under ``.opencode/templates/specter``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from specter.errors import ConfigError
from specter.paths import ensure_within
from specter.util import atomic_write_text, ensure_private_dir

SKILL_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
AGENT_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TEMPLATE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


@dataclass(frozen=True)
class InstallResult:
    """Summary of an install attempt."""

    target: str
    installed: list[str]
    unchanged: list[str]
    conflicts_replaced: list[str]
    skills: int
    agents: int
    templates: int


@dataclass(frozen=True)
class BundleEntry:
    """One source file and its destination relative to the project root."""

    source: Path
    destination: Path
    kind: str

    @property
    def content(self) -> str:
        try:
            return self.source.read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigError(f"could not read bundled plugin file {self.source}: {exc}") from exc


def bundle_directory() -> Path:
    """Locate the bundled ``plugin/`` directory in source or wheel installs."""

    here = Path(__file__).resolve()
    candidates = [
        here.parent / "plugin",
        here.parents[2] / "plugin" if len(here.parents) > 2 else here.parent / "plugin",
    ]
    for candidate in candidates:
        if (
            (candidate / "skills").is_dir()
            and (candidate / "agents").is_dir()
            and (candidate / "templates").is_dir()
        ):
            return candidate
    raise ConfigError(
        "the bundled Opencode plugin files are missing from this specter installation",
        hint="reinstall specter from a complete source checkout or wheel",
    )


def collect_bundle() -> list[BundleEntry]:
    """Discover the bundled skills, agents, and templates."""

    root = bundle_directory()
    entries: list[BundleEntry] = []
    skill_dirs = sorted(path for path in (root / "skills").iterdir() if path.is_dir())
    for skill_dir in skill_dirs:
        skill_id = skill_dir.name
        if not SKILL_ID_RE.fullmatch(skill_id):
            raise ConfigError(f"invalid bundled skill id: {skill_id!r}")
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.is_file():
            raise ConfigError(f"bundled skill is missing SKILL.md: {skill_dir}")
        entries.append(
            BundleEntry(
                source=skill_file,
                destination=Path(".opencode") / "skills" / skill_id / "SKILL.md",
                kind="skill",
            )
        )
    for agent_file in sorted((root / "agents").glob("*.md")):
        agent_name = agent_file.stem
        if not AGENT_NAME_RE.fullmatch(agent_name):
            raise ConfigError(f"invalid bundled agent name: {agent_name!r}")
        entries.append(
            BundleEntry(
                source=agent_file,
                destination=Path(".opencode") / "agents" / f"{agent_name}.md",
                kind="agent",
            )
        )
    for template_file in sorted(path for path in (root / "templates").iterdir() if path.is_file()):
        template_name = template_file.name
        if not TEMPLATE_NAME_RE.fullmatch(template_name):
            raise ConfigError(f"invalid bundled template name: {template_name!r}")
        entries.append(
            BundleEntry(
                source=template_file,
                destination=Path(".opencode") / "templates" / "specter" / template_name,
                kind="template",
            )
        )
    if not entries:
        raise ConfigError("the bundled Opencode plugin is empty")
    return entries


def install_plugin(target_root: Path, *, force: bool = False) -> InstallResult:
    """Copy the bundle below ``target_root/.opencode``.

    Returns a summary. On any conflict the function raises before writing, so a
    partial install cannot occur.
    """

    root = target_root.resolve()
    if not root.is_dir():
        raise ConfigError(f"install target is not a directory: {root}")
    entries = collect_bundle()
    conflicts: list[str] = []
    for entry in entries:
        destination = ensure_within(root, root / entry.destination, label="plugin destination")
        if destination.is_dir():
            raise ConfigError(
                f"plugin destination is a directory: {destination}",
                hint="remove or rename that directory before installing",
            )
        if destination.exists() and destination.read_bytes() != entry.content.encode("utf-8"):
            conflicts.append(entry.destination.as_posix())
    if conflicts and not force:
        raise ConfigError(
            "refusing to overwrite existing Opencode files:\n"
            + "\n".join(f"  - {path}" for path in conflicts),
            hint="re-run with --force to replace them",
        )

    installed: list[str] = []
    unchanged: list[str] = []
    for entry in entries:
        destination = ensure_within(root, root / entry.destination, label="plugin destination")
        expected = entry.content
        if destination.exists() and destination.read_text(encoding="utf-8") == expected:
            unchanged.append(entry.destination.as_posix())
            continue
        try:
            ensure_private_dir(destination.parent)
            atomic_write_text(destination, expected)
        except OSError as exc:
            raise ConfigError(f"could not install {entry.destination}: {exc}") from exc
        installed.append(entry.destination.as_posix())
    return InstallResult(
        target=str(root),
        installed=installed,
        unchanged=unchanged,
        conflicts_replaced=conflicts if force else [],
        skills=sum(1 for entry in entries if entry.kind == "skill"),
        agents=sum(1 for entry in entries if entry.kind == "agent"),
        templates=sum(1 for entry in entries if entry.kind == "template"),
    )


def install_target(target: str | None, *, cwd: Path) -> Path:
    """Resolve an explicit or default install target."""

    candidate = Path(target).expanduser() if target else cwd
    if not candidate.is_absolute():
        candidate = cwd / candidate
    resolved = candidate.resolve()
    if not resolved.is_dir():
        raise ConfigError(f"install target is not a directory: {resolved}")
    return resolved
