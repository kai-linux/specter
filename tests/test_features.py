"""init -> new -> status, duplicate handling, and next-step guidance."""

from __future__ import annotations

import json
from pathlib import Path

from specter.config import load_config
from specter.features import next_action
from specter.state import Approval, new_state
from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    prepare_approved,
    prepare_planned,
    run_cli,
    write_brief,
)


def test_init_new_status_end_to_end(tmp_path: Path) -> None:
    init_project(tmp_path, "sample")
    new_feature(tmp_path, "add-discount", title="Add percentage discount")
    result = assert_ok(run_cli(tmp_path, "status", "add-discount", "--json"))
    payload = json_stdout(result)
    assert payload["ok"] is True
    assert payload["feature"] == "add-discount"
    assert payload["title"] == "Add percentage discount"
    assert payload["stage"] == "draft"
    assert payload["tasks"]["total"] == 0
    assert payload["next"]["action"] == "write_brief"
    assert payload["blockers"] == []


def test_duplicate_feature_is_rejected(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_code(run_cli(tmp_path, "new", "add-discount", "--title", "Again"), 2)
    assert "already exists" in result.stderr


def test_status_with_no_features_is_valid(tmp_path: Path) -> None:
    init_project(tmp_path)
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "--json")))
    assert payload["features"] == []


def test_status_json_has_stable_keys(tmp_path: Path) -> None:
    prepare_planned(tmp_path)
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    expected = {
        "ok",
        "feature",
        "title",
        "stage",
        "approvals",
        "tasks",
        "tasks_error",
        "active_task",
        "latest_run",
        "latest_test",
        "review",
        "blockers",
        "warnings",
        "blocked_reason",
        "updated_at",
        "next",
    }
    assert expected <= set(payload)
    assert payload["stage"] == "planned"
    assert payload["tasks"]["total"] == 1
    assert payload["next"]["action"] == "approve_design"


def test_starter_artifacts_fail_validation(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    result = assert_code(run_cli(tmp_path, "check", "brief", "add-discount"), 1)
    assert "check failed" in result.stderr
    payload = json_stdout(assert_code(run_cli(tmp_path, "status", "add-discount", "--json"), 0))
    assert payload["stage"] == "draft"


def test_new_rejects_unsafe_title(tmp_path: Path) -> None:
    init_project(tmp_path)
    result = assert_code(run_cli(tmp_path, "new", "x", "--title", "bad <title>"), 2)
    assert "title" in result.stderr


def test_new_requires_valid_slug(tmp_path: Path) -> None:
    init_project(tmp_path)
    result = assert_code(run_cli(tmp_path, "new", "../escape", "--title", "Escape"), 2)
    assert "slug" in result.stderr


def test_next_action_table(tmp_path: Path) -> None:
    init_project(tmp_path)
    config = load_config(tmp_path)
    state = new_state("demo")

    def command_for(current: object) -> str:
        action = next_action(
            slug="demo",
            state=current,  # type: ignore[arg-type]
            config=config,
            tasks_document=None,
            tasks_error=None,
            test_records=[],
        )
        return str(action["action"])

    assert command_for(state) == "write_brief"
    state.stage = "specified"
    assert command_for(state) == "write_plan"
    state.stage = "planned"
    assert command_for(state) == "approve_design"
    state.stage = "approved"
    assert command_for(state) == "approve_build"
    state.approvals["build"] = Approval(by="kai", at="2026-12-01T08:00:00Z")
    assert command_for(state) == "start_build"
    state.stage = "blocked"
    state.blocked_reason = "waiting"
    state.blocked_from = "approved"
    assert command_for(state) == "unblock"


def test_check_brief_and_plan_advance_stages(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    assert_ok(run_cli(tmp_path, "check", "brief", "add-discount"))
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "specified"
    assert status["next"]["action"] == "write_plan"


def test_status_all_features(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path, "one", title="One")
    new_feature(tmp_path, "two", title="Two")
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "--json")))
    assert [feature["feature"] for feature in payload["features"]] == ["one", "two"]


def test_status_shows_approvals_after_approval(tmp_path: Path) -> None:
    prepare_planned(tmp_path)
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert payload["stage"] == "approved"
    assert payload["approvals"]["design"]["by"] == "kai"
    assert payload["next"]["action"] == "approve_build"


def test_approved_next_action_is_build_start(tmp_path: Path) -> None:
    prepare_approved(tmp_path)
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert payload["next"]["action"] == "start_build"


def test_new_writes_valid_json_state(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    state = json.loads(
        (tmp_path / ".specter/local" / "features" / "add-discount" / "state.json").read_text(
            encoding="utf-8"
        )
    )
    assert state["feature"] == "add-discount"
    assert state["stage"] == "draft"
    assert state["title"] == "Discount feature"


def test_status_warns_when_first_test_run_is_green(tmp_path: Path) -> None:
    from tests.support import prepare_building, record_green

    prepare_building(tmp_path)
    record_green(tmp_path)
    payload = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert any("first recorded test run was green" in warning for warning in payload["warnings"])
    assert payload["next"]["action"] == "finish_task"
