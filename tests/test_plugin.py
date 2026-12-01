"""The bundled Opencode skills/agents and the install-plugin command."""

from __future__ import annotations

from pathlib import Path

from specter.plugin_install import bundle_directory, collect_bundle
from tests.support import assert_code, assert_ok, json_stdout, run_cli

SKILL_IDS = {
    "specter-init",
    "specter-new",
    "specter-next",
    "specter-status",
    "specter-spec",
    "specter-plan",
    "specter-build",
    "specter-verify",
    "specter-fix",
    "specter-grill",
    "specter-compile",
    "specter-handoff",
    "specter-verify-work-order",
}
AGENT_NAMES = {"planner", "builder", "reviewer"}


def test_bundle_has_thirteen_skills_and_three_agents() -> None:
    entries = collect_bundle()
    skills = {entry.destination.parent.name for entry in entries if entry.kind == "skill"}
    agents = {entry.destination.stem for entry in entries if entry.kind == "agent"}
    assert skills == SKILL_IDS
    assert agents == AGENT_NAMES
    assert len(entries) == 16


def test_every_skill_states_the_required_sections() -> None:
    required = (
        "## Purpose",
        "## Required inputs",
        "## Exact CLI calls",
        "## Gates",
        "## Stop conditions",
        "## Failure handling",
    )
    for entry in collect_bundle():
        if entry.kind != "skill":
            continue
        text = entry.content
        assert text.startswith("---\n")
        for heading in required:
            assert heading in text, f"{entry.source} is missing {heading}"
        assert "specter" in text


def test_agents_are_subagents_with_permissions() -> None:
    for entry in collect_bundle():
        if entry.kind != "agent":
            continue
        text = entry.content
        assert "mode: subagent" in text
        assert "description:" in text
        assert "Never commit" in text or "never commit" in text
        assert "approve" in text
    reviewer = (bundle_directory() / "agents" / "reviewer.md").read_text(encoding="utf-8")
    assert "review.json" in reviewer
    assert "action: shell" in reviewer
    assert "effect: deny" in reviewer


def test_bundle_has_no_claude_specific_files() -> None:
    root = bundle_directory()
    for path in root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8").casefold()
            assert "claude" not in text
    assert not (root.parent / ".claude-plugin").exists()


def test_install_plugin_defaults_to_current_directory(tmp_path: Path) -> None:
    payload = json_stdout(assert_ok(run_cli(tmp_path, "install-plugin", "--json")))
    assert payload["skills"] == 13
    assert payload["agents"] == 3
    assert len(payload["installed"]) == 16
    for skill_id in SKILL_IDS:
        assert (tmp_path / ".opencode" / "skills" / skill_id / "SKILL.md").is_file()
    for agent in AGENT_NAMES:
        assert (tmp_path / ".opencode" / "agents" / f"{agent}.md").is_file()
    assert not (tmp_path / ".opencode" / "opencode.json").exists()


def test_install_plugin_is_idempotent(tmp_path: Path) -> None:
    assert_ok(run_cli(tmp_path, "install-plugin"))
    payload = json_stdout(assert_ok(run_cli(tmp_path, "install-plugin", "--json")))
    assert payload["installed"] == []
    assert len(payload["unchanged"]) == 16


def test_install_plugin_refuses_conflicts_without_force(tmp_path: Path) -> None:
    assert_ok(run_cli(tmp_path, "install-plugin"))
    target = tmp_path / ".opencode" / "skills" / "specter-init" / "SKILL.md"
    target.write_text("local customization\n", encoding="utf-8")
    result = assert_code(run_cli(tmp_path, "install-plugin"), 2)
    assert "refusing to overwrite" in result.stderr
    assert target.read_text(encoding="utf-8") == "local customization\n"

    payload = json_stdout(assert_ok(run_cli(tmp_path, "install-plugin", "--force", "--json")))
    assert payload["conflicts_replaced"] == [".opencode/skills/specter-init/SKILL.md"]
    assert target.read_text(encoding="utf-8").startswith("---\nname: Specter Init")


def test_install_plugin_target_and_validation(tmp_path: Path) -> None:
    target = tmp_path / "project"
    target.mkdir()
    payload = json_stdout(
        assert_ok(run_cli(tmp_path, "install-plugin", "--target", "project", "--json"))
    )
    assert payload["target"] == str(target)
    assert (target / ".opencode" / "skills" / "specter-next" / "SKILL.md").is_file()
    file_target = tmp_path / "not-a-directory"
    file_target.write_text("x", encoding="utf-8")
    result = assert_code(run_cli(tmp_path, "install-plugin", "--target", "not-a-directory"), 2)
    assert "not a directory" in result.stderr


def test_plugin_bundle_is_not_in_state(tmp_path: Path) -> None:
    assert_ok(run_cli(tmp_path, "install-plugin"))
    assert not (tmp_path / ".specter/local").exists()
