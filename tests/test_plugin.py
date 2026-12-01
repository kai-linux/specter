"""The bundled Opencode skills/agents and the install-plugin command."""

from __future__ import annotations

import json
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
AGENT_NAMES = {"planner", "builder", "reviewer", "specter-grill-reviewer"}
TEMPLATE_NAMES = {"brief.md", "design.md", "tasks.json"}


def test_bundle_has_thirteen_skills_four_agents_and_three_templates() -> None:
    entries = collect_bundle()
    skills = {entry.destination.parent.name for entry in entries if entry.kind == "skill"}
    agents = {entry.destination.stem for entry in entries if entry.kind == "agent"}
    templates = {entry.destination.name for entry in entries if entry.kind == "template"}
    assert skills == SKILL_IDS
    assert agents == AGENT_NAMES
    assert templates == TEMPLATE_NAMES
    assert len(entries) == 20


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
    assert "Privacy" in reviewer
    assert "Security" in reviewer
    grill_reviewer = (bundle_directory() / "agents" / "specter-grill-reviewer.md").read_text(
        encoding="utf-8"
    )
    assert "read-only" in grill_reviewer
    assert "INCONCLUSIVE" in grill_reviewer
    assert "Testability" in grill_reviewer
    assert "action: edit" in grill_reviewer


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
    assert payload["agents"] == 4
    assert payload["templates"] == 3
    assert len(payload["installed"]) == 20
    for skill_id in SKILL_IDS:
        assert (tmp_path / ".opencode" / "skills" / skill_id / "SKILL.md").is_file()
    for agent in AGENT_NAMES:
        assert (tmp_path / ".opencode" / "agents" / f"{agent}.md").is_file()
    for template in TEMPLATE_NAMES:
        assert (tmp_path / ".opencode" / "templates" / "specter" / template).is_file()
    assert not (tmp_path / ".opencode" / "opencode.json").exists()


def test_install_plugin_is_idempotent(tmp_path: Path) -> None:
    assert_ok(run_cli(tmp_path, "install-plugin"))
    payload = json_stdout(assert_ok(run_cli(tmp_path, "install-plugin", "--json")))
    assert payload["installed"] == []
    assert len(payload["unchanged"]) == 20


def test_templates_match_the_validators(tmp_path: Path) -> None:
    """The installed templates carry the sections the CLI checks."""

    assert_ok(run_cli(tmp_path, "install-plugin"))
    brief = (tmp_path / ".opencode" / "templates" / "specter" / "brief.md").read_text(
        encoding="utf-8"
    )
    for heading in ("Problem", "Goals", "Non-goals", "Acceptance criteria", "Constraints", "Risks"):
        assert f"## {heading}" in brief
    design = (tmp_path / ".opencode" / "templates" / "specter" / "design.md").read_text(
        encoding="utf-8"
    )
    for heading in (
        "Approach",
        "Interfaces",
        "Data changes",
        "Task breakdown",
        "Test strategy",
        "Rollback",
    ):
        assert f"## {heading}" in design
    tasks = json.loads(
        (tmp_path / ".opencode" / "templates" / "specter" / "tasks.json").read_text(
            encoding="utf-8"
        )
    )
    assert tasks["schema_version"] == 1
    assert tasks["tasks"][0]["status"] == "todo"
    assert tasks["tasks"][0]["acceptance"]


def test_grill_skill_dispatches_the_adversarial_reviewer() -> None:
    text = (bundle_directory() / "skills" / "specter-grill" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "specter-grill-reviewer" in text
    assert "PASS" in text
    assert "accepted risk" in text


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
