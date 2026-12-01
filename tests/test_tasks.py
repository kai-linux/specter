"""Task validation, dependency rules, status transitions, and gates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from specter.errors import CheckFailed, StateError
from specter.tasks import (
    all_done,
    change_status,
    find_task,
    start_first_eligible,
    task_counts,
    tasks_from_data,
    tasks_issues,
)
from tests.support import (
    assert_code,
    assert_ok,
    init_project,
    json_stdout,
    new_feature,
    prepare_building,
    prepare_planned,
    record_green,
    record_red,
    run_cli,
    write_brief,
    write_design,
    write_tasks,
)

START = "2026-12-01T08:00:00.000000Z"
LATER = "2026-12-01T08:01:00.000000Z"


def make_tasks(tasks: list[dict[str, Any]]) -> Any:
    data = {"schema_version": 1, "tasks": tasks}
    assert tasks_issues(data) == []
    return tasks_from_data(data)


def task(
    task_id: str,
    *,
    status: str = "todo",
    depends_on: list[str] | None = None,
    acceptance: list[str] | None = None,
    started_at: str | None = None,
    completed_at: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": task_id,
        "title": f"Task {task_id}",
        "status": status,
        "depends_on": depends_on or [],
        "acceptance": (acceptance if acceptance is not None else ["Given a, when b, then c."]),
    }
    if started_at is not None:
        item["started_at"] = started_at
    if completed_at is not None:
        item["completed_at"] = completed_at
    return item


def test_valid_tasks_and_counts() -> None:
    document = make_tasks([task("T1"), task("T2", depends_on=["T1"])])
    assert task_counts(document) == {
        "todo": 2,
        "in_progress": 0,
        "done": 0,
        "blocked": 0,
        "total": 2,
    }
    assert not all_done(document)


@pytest.mark.parametrize(
    "tasks, expected",
    [
        ([], "at least one task"),
        (
            [
                {
                    "id": "",
                    "title": "x",
                    "status": "todo",
                    "depends_on": [],
                    "acceptance": ["a"],
                }
            ],
            ".id",
        ),
        ([task("T1", acceptance=[])], "acceptance"),
        ([task("T1"), task("T1")], "duplicates"),
        ([task("T1", depends_on=["missing"])], "unknown task"),
        ([task("T1", depends_on=["T1"])], "itself"),
        ([task("T1", status="nope")], "status"),
        ([task("T1", status="in_progress")], "started_at"),
        ([task("T1", status="done")], "started_at"),
    ],
)
def test_invalid_task_documents(tasks: list[dict[str, Any]], expected: str) -> None:
    issues = tasks_issues({"schema_version": 1, "tasks": tasks})
    assert any(expected in issue for issue in issues)


def test_dependency_status_consistency_is_checked() -> None:
    data = {
        "schema_version": 1,
        "tasks": [
            task("T1", status="in_progress", started_at=START),
            task("T2", depends_on=["T1"], status="done", started_at=START, completed_at=LATER),
        ],
    }
    issues = tasks_issues(data)
    assert any("dependency" in issue for issue in issues)


def test_cycle_is_detected() -> None:
    data = {
        "schema_version": 1,
        "tasks": [
            task("T1", depends_on=["T2"]),
            task("T2", depends_on=["T1"]),
        ],
    }
    assert any("cycle" in issue for issue in tasks_issues(data))


def test_change_status_start_and_done_rules() -> None:
    document = make_tasks([task("T1"), task("T2", depends_on=["T1"])])
    started = change_status(document, "T1", "in_progress", now=START, test_finished_at=None)
    assert started.status == "in_progress"
    assert started.started_at == START
    assert start_first_eligible(document, now=START) is None
    with pytest.raises(StateError):
        change_status(document, "T2", "in_progress", now=START, test_finished_at=None)
    with pytest.raises(CheckFailed):
        change_status(document, "T1", "done", now=LATER, test_finished_at=None)
    with pytest.raises(CheckFailed):
        change_status(document, "T1", "done", now=LATER, test_finished_at="2026-12-01T07:00:00Z")
    done = change_status(document, "T1", "done", now=LATER, test_finished_at=LATER)
    assert done.status == "done"
    assert done.completed_at == LATER
    with pytest.raises(StateError):
        change_status(document, "T1", "todo", now=LATER, test_finished_at=None)
    second = start_first_eligible(document, now=LATER)
    assert second is not None
    assert second.id == "T2"


def test_done_requires_acceptance_criteria() -> None:
    document = make_tasks([task("T1")])
    find_task(document, "T1").acceptance = []
    change_status(document, "T1", "in_progress", now=START, test_finished_at=None)
    with pytest.raises(CheckFailed):
        change_status(document, "T1", "done", now=LATER, test_finished_at=LATER)


def test_blocked_and_reset_transitions() -> None:
    document = make_tasks([task("T1")])
    change_status(document, "T1", "in_progress", now=START, test_finished_at=None)
    change_status(document, "T1", "blocked", now=LATER, test_finished_at=None, reason="waiting")
    assert find_task(document, "T1").blocked_reason == "waiting"
    change_status(document, "T1", "todo", now=LATER, test_finished_at=None)
    assert find_task(document, "T1").started_at is None
    assert find_task(document, "T1").blocked_reason is None


def test_build_gates_and_task_status_through_cli(tmp_path: Path) -> None:
    prepare_planned(tmp_path)
    result = assert_code(run_cli(tmp_path, "build", "start", "add-discount", "--by", "kai"), 2)
    assert "approved" in result.stderr

    result = assert_code(
        run_cli(tmp_path, "approve", "add-discount", "--gate", "build", "--by", "kai"), 2
    )
    assert "design approval" in result.stderr

    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    result = assert_code(
        run_cli(tmp_path, "task", "set", "add-discount", "T1", "--status", "in_progress"), 2
    )
    assert "building" in result.stderr

    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "build", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "build", "start", "add-discount", "--by", "kai"))
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "building"
    assert status["tasks"]["in_progress"] == 1
    assert status["active_task"] == "T1"


def test_task_done_requires_a_passing_test(tmp_path: Path) -> None:
    prepare_building(tmp_path)
    result = assert_code(
        run_cli(tmp_path, "task", "set", "add-discount", "T1", "--status", "done"), 1
    )
    assert "passing test" in result.stderr
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "building"
    assert status["tasks"]["in_progress"] == 1


def test_task_done_after_red_only_still_fails(tmp_path: Path) -> None:
    prepare_building(tmp_path)
    record_red(tmp_path)
    result = assert_code(
        run_cli(tmp_path, "task", "set", "add-discount", "T1", "--status", "done"), 1
    )
    assert "passing test" in result.stderr


def test_task_done_with_green_advances_to_built(tmp_path: Path) -> None:
    prepare_building(tmp_path)
    record_red(tmp_path)
    record_green(tmp_path)
    assert_ok(run_cli(tmp_path, "task", "set", "add-discount", "T1", "--status", "done"))
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["stage"] == "built"
    assert status["tasks"]["done"] == 1


def test_approval_is_idempotent(tmp_path: Path) -> None:
    prepare_planned(tmp_path)
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "ada"))
    status = json_stdout(assert_ok(run_cli(tmp_path, "status", "add-discount", "--json")))
    assert status["approvals"]["design"]["by"] == "ada"
    assert status["stage"] == "approved"


def test_build_start_starts_first_eligible_task(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_brief(tmp_path, "add-discount")
    assert_ok(run_cli(tmp_path, "check", "brief", "add-discount"))
    write_design(tmp_path, "add-discount")
    write_tasks(
        tmp_path,
        "add-discount",
        [
            task("T1", status="todo"),
            task("T2", depends_on=["T1"]),
        ],
    )
    assert_ok(run_cli(tmp_path, "check", "plan", "add-discount"))
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "design", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "approve", "add-discount", "--gate", "build", "--by", "kai"))
    assert_ok(run_cli(tmp_path, "build", "start", "add-discount", "--by", "kai"))
    tasks = json.loads(
        (tmp_path / ".specter/local" / "features" / "add-discount" / "tasks.json").read_text(
            encoding="utf-8"
        )
    )
    assert tasks["tasks"][0]["status"] == "in_progress"
    assert tasks["tasks"][1]["status"] == "todo"
