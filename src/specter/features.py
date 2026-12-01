"""Project initialization, feature creation, status, and next-step guidance."""

from __future__ import annotations

import json
import re
import shlex
import shutil
from importlib import resources
from pathlib import Path
from typing import Any

from specter.config import Config, init_config, load_config, validate_project_name, write_rules
from specter.errors import CheckFailed, ConfigError
from specter.evidence import (
    latest_run,
    read_evidence,
    summarize_run,
)
from specter.paths import (
    SLUG_PATTERN,
    display_path,
    ensure_feature_subdir,
    feature_dir,
    features_dir,
    find_init_root,
    migrate_local_state,
    state_dir,
    validate_slug,
)
from specter.review import inspect_review
from specter.state import State, load_state, new_state, save_state, transition
from specter.tasks import (
    TASK_STATUSES,
    TasksFile,
    all_done,
    load_tasks,
    next_task,
    read_tasks_data,
    task_counts,
)
from specter.util import (
    atomic_write_text,
    ensure_private_dir,
    parse_timestamp,
    write_json,
)


def init_project(start: Path, project_name: str | None = None) -> dict[str, Any]:
    """Create ``.specter/local/`` and its default files, idempotently.

    A project still using the legacy ``.delivery/`` directory is migrated in
    place, so ``specter init`` doubles as the upgrade command.
    """

    root = find_init_root(start)
    migrated = migrate_local_state(root)
    name = validate_project_name(project_name if project_name is not None else root.name)
    directory = state_dir(root)
    try:
        ensure_private_dir(directory)
    except OSError as exc:
        raise ConfigError(f"could not create {directory.name}: {exc}") from exc
    config, config_created = init_config(root, name)
    rules_created = write_rules(root)
    try:
        ensure_private_dir(features_dir(root))
    except OSError as exc:
        raise ConfigError(f"could not create the features directory: {exc}") from exc
    return {
        "root": root,
        "project": config.project_name,
        "config_created": config_created,
        "rules_created": rules_created,
        "state_dir": display_path(directory, root),
        "migrated": migrated["migrated"],
    }


def new_feature(root: Path, slug: str, title: str) -> dict[str, Any]:
    """Create a new feature in ``draft`` with starter artifacts."""

    load_config(root)
    validate_slug(slug)
    clean_title = validate_title(title)
    directory = feature_dir(root, slug, must_exist=False)
    if directory.exists() or directory.is_symlink():
        raise ConfigError(
            f"feature already exists: {slug}",
            hint="choose another slug or run 'specter status'",
        )
    ensure_private_dir(features_dir(root))
    try:
        ensure_private_dir(directory)
        atomic_write_text(directory / "brief.md", render_template("brief.md", clean_title))
        atomic_write_text(directory / "design.md", render_template("design.md", clean_title))
        write_json(directory / "tasks.json", json.loads(_template("tasks.json")))
        save_state(root, new_state(slug, title=clean_title))
        ensure_feature_subdir(root, slug, "evidence")
        ensure_feature_subdir(root, slug, "runs")
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    state = load_state(root, slug)
    return {
        "feature": slug,
        "title": clean_title,
        "stage": state.stage,
        "directory": display_path(directory, root),
        "next": next_action(
            slug=slug,
            state=state,
            config=load_config(root),
            tasks_document=None,
            tasks_error=None,
            test_records=[],
        ),
    }


def validate_title(title: str) -> str:
    """Validate a feature title used in generated Markdown headings."""

    if not isinstance(title, str):
        raise ConfigError("title must be text")
    clean = re.sub(r"\s+", " ", title).strip()
    if not clean:
        raise ConfigError("title must not be empty")
    if len(clean) > 200:
        raise ConfigError("title must be at most 200 characters")
    if any(ord(character) < 32 for character in clean):
        raise ConfigError("title must not contain control characters")
    if any(character in clean for character in "<>{}"):
        raise ConfigError("title must not contain '<', '>', '{', or '}'")
    return clean


def list_feature_slugs(root: Path) -> list[str]:
    directory = features_dir(root)
    if not directory.is_dir():
        return []
    slugs = [
        child.name
        for child in directory.iterdir()
        if child.is_dir() and not child.name.startswith(".") and SLUG_PATTERN.fullmatch(child.name)
    ]
    return sorted(slugs)


def list_statuses(root: Path, config: Config) -> list[dict[str, Any]]:
    return [feature_status(root, config, slug) for slug in list_feature_slugs(root)]


def feature_status(root: Path, config: Config, slug: str) -> dict[str, Any]:
    """Build the stable status object for one feature."""

    state = load_state(root, slug)
    warnings: list[str] = []
    blockers: list[dict[str, str]] = []

    tasks_document: TasksFile | None = None
    tasks_error: str | None = None
    tasks_counts: dict[str, int] | None = None
    if state.stage in {"draft", "specified"}:
        # The plan is expected to be incomplete before `check plan`. Report
        # tolerant counts instead of treating the starter file as an error.
        try:
            raw_tasks = read_tasks_data(root, slug)
        except ConfigError as exc:
            tasks_error = exc.message
        else:
            tasks_counts = _tolerant_task_counts(raw_tasks)
    else:
        try:
            tasks_document = load_tasks(root, slug)
        except (CheckFailed, ConfigError) as exc:
            tasks_error = exc.message
        else:
            tasks_counts = task_counts(tasks_document)

    records: list[dict[str, Any]] = []
    try:
        records = read_evidence(root, slug)
    except ConfigError as exc:
        warnings.append(f"could not read evidence: {exc.message}")
    latest = records[-1] if records else None
    test_records = [record for record in records if record.get("kind") == "test"]
    latest_test = test_records[-1] if test_records else None

    review = inspect_review(root, slug)

    if state.blocked_reason:
        blockers.append(
            {"kind": "feature", "message": f"feature is blocked: {state.blocked_reason}"}
        )
    if tasks_error is not None:
        warnings.append(tasks_error)
    if tasks_document is not None:
        for task in tasks_document.tasks:
            if task.status == "blocked":
                message = f"task {task.id} is blocked"
                if task.blocked_reason:
                    message += f": {task.blocked_reason}"
                blockers.append({"kind": "task", "message": message})
    if state.stage in {"building", "built"}:
        for gate in ("design", "build"):
            if gate not in state.approvals:
                blockers.append(
                    {
                        "kind": "approval",
                        "message": f"missing {gate} approval for stage {state.stage}",
                    }
                )
    if latest_test is not None and latest_test.get("result") == "fail":
        blockers.append(
            {
                "kind": "test",
                "message": (
                    f"latest test run {latest_test.get('run_id')} failed "
                    f"(exit {latest_test.get('exit_code')})"
                ),
            }
        )
    if review.present and not review.valid:
        warnings.append(
            "review.json is invalid: " + (review.issues[0] if review.issues else "unknown problem")
        )
    if review.valid:
        for finding in review.blockers:
            blockers.append(
                {
                    "kind": "review",
                    "message": (f"review blocker {finding.get('code')}: {finding.get('message')}"),
                }
            )
    if test_records and test_records[0].get("result") == "pass":
        warnings.append(
            "the first recorded test run was green; no failing run was recorded before it "
            "(allowed in v0.1, but weak TDD evidence)"
        )

    active_task = next_task(tasks_document) if tasks_document is not None else None
    status = {
        "feature": slug,
        "title": state.title or slug,
        "stage": state.stage,
        "approvals": {
            gate: (
                {"by": state.approvals[gate].by, "at": state.approvals[gate].at}
                if gate in state.approvals
                else None
            )
            for gate in ("design", "build")
        },
        "tasks": tasks_counts,
        "tasks_error": tasks_error,
        "active_task": active_task.id if active_task is not None else None,
        "latest_run": summarize_run(latest),
        "latest_test": summarize_run(latest_test),
        "review": review.to_dict(),
        "blockers": blockers,
        "warnings": warnings,
        "blocked_reason": state.blocked_reason,
        "updated_at": state.updated_at,
        "next": next_action(
            slug=slug,
            state=state,
            config=config,
            tasks_document=tasks_document,
            tasks_error=tasks_error,
            test_records=test_records,
        ),
    }
    return status


def next_action(
    *,
    slug: str,
    state: State,
    config: Config,
    tasks_document: TasksFile | None,
    tasks_error: str | None,
    test_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return exactly one deterministic next step for a stage.

    The function reads only artifacts already in hand. It never checks whether
    a missing file was written.
    """

    test_command = shlex.join(config.test_command)
    run_pass = f"specter run {slug} --kind test --expect pass -- {test_command}"
    run_fail = f"specter run {slug} --kind test --expect fail -- {test_command}"

    if state.stage == "draft":
        return _action(
            "write_brief",
            "Write brief.md, then validate it.",
            f"specter check brief {slug}",
        )
    if state.stage == "specified":
        return _action(
            "write_plan",
            "Write design.md and tasks.json, then validate the plan.",
            f"specter check plan {slug}",
        )
    if state.stage == "planned":
        return _action(
            "approve_design",
            "Review the design, then record design approval from a human.",
            f"specter approve {slug} --gate design --by <name>",
        )
    if state.stage == "approved":
        if "build" not in state.approvals:
            return _action(
                "approve_build",
                "Record build approval from a human.",
                f"specter approve {slug} --gate build --by <name>",
            )
        return _action(
            "start_build",
            "Enter the building stage; the first eligible task will start.",
            f"specter build start {slug} --by <name>",
        )
    if state.stage == "building":
        if tasks_error is not None or tasks_document is None:
            return _action(
                "fix_tasks",
                "Repair tasks.json before continuing.",
                "specter doctor --json",
            )
        if all_done(tasks_document):
            latest_test = test_records[-1] if test_records else None
            if latest_test is not None and latest_test.get("result") == "pass":
                return _action(
                    "verify",
                    "Write or refresh review.json, then run verification.",
                    f"specter verify {slug}",
                )
            return _action(
                "run_green",
                "All tasks are done; record a passing test run.",
                run_pass,
            )
        active = next_task(tasks_document)
        if active is None:
            return _action(
                "resolve_blocked_tasks",
                "No task is eligible; resolve blocked tasks or dependencies.",
                None,
            )
        if active.status == "todo":
            return _action(
                "start_task",
                f"Start task {active.id}: {active.title}.",
                f"specter task set {slug} {active.id} --status in_progress",
            )
        started = (
            parse_timestamp(active.started_at, field="task started_at")
            if active.started_at is not None
            else None
        )
        relevant = [
            record
            for record in test_records
            if started is None
            or parse_timestamp(str(record["finished_at"]), field="test finished_at") >= started
        ]
        latest = relevant[-1] if relevant else None
        if latest is not None and latest.get("result") == "pass":
            return _action(
                "finish_task",
                f"Mark task {active.id} done; it has a passing test after it started.",
                f"specter task set {slug} {active.id} --status done",
            )
        has_red = any(record.get("result") == "fail" for record in relevant)
        if has_red:
            return _action(
                "run_green",
                f"Implement task {active.id}, then record a passing test run.",
                run_pass,
            )
        return _action(
            "run_red",
            f"Write a failing test for task {active.id}, then record it.",
            run_fail,
        )
    if state.stage == "built":
        return _action(
            "verify",
            "Write or refresh review.json, then run verification.",
            f"specter verify {slug}",
        )
    if state.stage == "verified":
        return _action(
            "done",
            "Feature is verified; no further action is required.",
            None,
        )
    if state.stage == "blocked":
        return _action(
            "unblock",
            "Resolve the blocker, then resume with an explicit reason.",
            f"specter unblock {slug} --reason <reason>",
        )
    return _action("unknown", f"No guidance for stage {state.stage!r}.", None)


def maybe_mark_built(root: Path, state: State, tasks_document: TasksFile) -> bool:
    """Advance ``building`` to ``built`` when all tasks and tests are green."""

    if state.stage != "building" or not all_done(tasks_document):
        return False
    latest = latest_run(root, state.feature, kind="test")
    if latest is None or latest.get("result") != "pass":
        return False
    transition(state, "built")
    save_state(root, state)
    return True


def _tolerant_task_counts(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("tasks"), list):
        return None
    counts = {status: 0 for status in TASK_STATUSES}
    total = 0
    for item in raw["tasks"]:
        if not isinstance(item, dict):
            continue
        total += 1
        status = item.get("status")
        if status in TASK_STATUSES:
            counts[status] += 1
    counts["total"] = total
    return counts


def render_template(name: str, title: str) -> str:
    return _template(name).replace("{{TITLE}}", title)


def _template(name: str) -> str:
    resource = resources.files("specter").joinpath("templates", name)
    return resource.read_text(encoding="utf-8")


def _action(action: str, summary: str, command: str | None) -> dict[str, Any]:
    return {"action": action, "summary": summary, "command": command}
