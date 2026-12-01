"""Task plans: validation, dependency ordering, and status transitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from specter.errors import CheckFailed, ConfigError, StateError
from specter.paths import feature_file, reject_hardlink, reject_symlink
from specter.util import is_timestamp, parse_timestamp, read_json, write_json

SCHEMA_VERSION = 1
TASK_STATUSES = ("todo", "in_progress", "done", "blocked")
MAX_TASK_ID_LENGTH = 64
KNOWN_TASK_KEYS = frozenset(
    {
        "id",
        "title",
        "status",
        "depends_on",
        "acceptance",
        "started_at",
        "completed_at",
        "blocked_reason",
    }
)


@dataclass
class Task:
    """One implementable task."""

    id: str
    title: str
    status: str
    depends_on: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    started_at: str | None = None
    completed_at: str | None = None
    blocked_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = dict(self.extra)
        data.update(
            {
                "id": self.id,
                "title": self.title,
                "status": self.status,
                "depends_on": list(self.depends_on),
                "acceptance": list(self.acceptance),
            }
        )
        if self.started_at is not None:
            data["started_at"] = self.started_at
        if self.completed_at is not None:
            data["completed_at"] = self.completed_at
        if self.blocked_reason is not None:
            data["blocked_reason"] = self.blocked_reason
        return data


@dataclass
class TasksFile:
    """The decoded ``tasks.json`` document."""

    schema_version: int
    tasks: list[Task]
    extra: dict[str, Any] = field(default_factory=dict)

    def by_id(self) -> dict[str, Task]:
        return {task.id: task for task in self.tasks}

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = dict(self.extra)
        data["schema_version"] = self.schema_version
        data["tasks"] = [task.to_dict() for task in self.tasks]
        return data


def tasks_path(root: Path, slug: str) -> Path:
    return feature_file(root, slug, "tasks.json")


def load_tasks(root: Path, slug: str) -> TasksFile:
    """Load ``tasks.json`` and require it to be fully valid.

    Missing or unreadable files raise :class:`ConfigError` (exit 2). Semantic
    problems raise :class:`CheckFailed` (exit 1) so agents can branch on a
    validation result.
    """

    path = tasks_path(root, slug)
    if not path.exists():
        raise ConfigError(
            f"tasks.json is missing for feature {slug!r}",
            hint="run 'specter new' again or restore the file",
        )
    reject_symlink(path, label=f"{slug}/tasks.json")
    reject_hardlink(path, label=f"{slug}/tasks.json")
    data = read_json(path, label=f"{slug}/tasks.json")
    issues = tasks_issues(data)
    if issues:
        raise CheckFailed(
            "tasks.json is invalid:\n" + "\n".join(f"  - {issue}" for issue in issues)
        )
    return tasks_from_data(data)


def read_tasks_data(root: Path, slug: str) -> Any:
    """Read the raw JSON document without semantic validation."""

    path = tasks_path(root, slug)
    if not path.exists():
        raise ConfigError(f"tasks.json is missing for feature {slug!r}")
    reject_symlink(path, label=f"{slug}/tasks.json")
    reject_hardlink(path, label=f"{slug}/tasks.json")
    return read_json(path, label=f"{slug}/tasks.json")


def tasks_issues(data: Any) -> list[str]:
    """Return every semantic problem with a decoded tasks document."""

    issues: list[str] = []
    if not isinstance(data, dict):
        return ["tasks.json must contain a JSON object"]
    schema_version = data.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        issues.append(f"schema_version must be the integer {SCHEMA_VERSION}")
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        issues.append("tasks must be an array")
        return issues
    if not raw_tasks:
        issues.append("tasks must contain at least one task")
        return issues

    seen_ids: dict[str, int] = {}
    dependency_map: dict[str, list[str]] = {}
    status_map: dict[str, str] = {}
    for index, item in enumerate(raw_tasks):
        prefix = f"tasks[{index}]"
        if not isinstance(item, dict):
            issues.append(f"{prefix} must be an object")
            continue
        task_id = item.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            issues.append(f"{prefix}.id must be a non-empty string")
            task_id = None
        else:
            task_id = task_id.strip()
            if len(task_id) > MAX_TASK_ID_LENGTH:
                issues.append(f"{prefix}.id must be at most {MAX_TASK_ID_LENGTH} characters")
            if any(character.isspace() for character in task_id):
                issues.append(f"{prefix}.id must not contain whitespace")
            if task_id in seen_ids:
                issues.append(f"{prefix}.id duplicates tasks[{seen_ids[task_id]}].id ({task_id!r})")
            else:
                seen_ids[task_id] = index

        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            issues.append(f"{prefix}.title must be a non-empty string")
        elif len(title.strip()) > 200:
            issues.append(f"{prefix}.title must be at most 200 characters")

        status = item.get("status")
        if status not in TASK_STATUSES:
            issues.append(f"{prefix}.status must be one of {', '.join(TASK_STATUSES)}")
        elif task_id is not None:
            status_map[task_id] = status

        depends_on = item.get("depends_on")
        if not isinstance(depends_on, list) or any(
            not isinstance(dependency, str) or not dependency.strip() for dependency in depends_on
        ):
            issues.append(f"{prefix}.depends_on must be an array of non-empty strings")
            depends_on = []
        else:
            cleaned_deps = [dependency.strip() for dependency in depends_on]
            if len(set(cleaned_deps)) != len(cleaned_deps):
                issues.append(f"{prefix}.depends_on must not contain duplicates")
            if task_id is not None and task_id in cleaned_deps:
                issues.append(f"{prefix}.depends_on must not reference itself")
            if task_id is not None:
                dependency_map[task_id] = cleaned_deps

        acceptance = item.get("acceptance")
        if not isinstance(acceptance, list) or not acceptance:
            issues.append(f"{prefix}.acceptance must be a non-empty array")
        elif any(
            not isinstance(criterion, str) or not criterion.strip() for criterion in acceptance
        ):
            issues.append(f"{prefix}.acceptance entries must be non-empty strings")

        started_at = item.get("started_at")
        completed_at = item.get("completed_at")
        if started_at is not None and not is_timestamp(started_at):
            issues.append(f"{prefix}.started_at must be an ISO 8601 timestamp")
        if completed_at is not None and not is_timestamp(completed_at):
            issues.append(f"{prefix}.completed_at must be an ISO 8601 timestamp")
        if (
            is_timestamp(started_at)
            and is_timestamp(completed_at)
            and parse_timestamp(completed_at) < parse_timestamp(started_at)
        ):
            issues.append(f"{prefix}.completed_at is earlier than started_at")
        if status == "in_progress" and started_at is None:
            issues.append(f"{prefix}.started_at is required for in_progress tasks")
        if status == "done":
            if started_at is None:
                issues.append(f"{prefix}.started_at is required for done tasks")
            if completed_at is None:
                issues.append(f"{prefix}.completed_at is required for done tasks")
        blocked_reason = item.get("blocked_reason")
        if blocked_reason is not None and (
            not isinstance(blocked_reason, str) or not blocked_reason.strip()
        ):
            issues.append(f"{prefix}.blocked_reason must be a non-empty string when set")

    for task_id, dependencies in dependency_map.items():
        for dependency in dependencies:
            if dependency not in seen_ids and dependency_map:
                issues.append(f"task {task_id!r} depends on unknown task {dependency!r}")
    for task_id, status in status_map.items():
        if status not in {"in_progress", "done"}:
            continue
        for dependency in dependency_map.get(task_id, []):
            if dependency not in status_map:
                continue
            if status_map[dependency] != "done":
                issues.append(
                    f"task {task_id!r} is {status} but dependency {dependency!r} "
                    f"is {status_map[dependency]!r}"
                )

    cycle = _find_cycle(dependency_map)
    if cycle is not None:
        issues.append("dependency cycle: " + " -> ".join(cycle))
    return issues


def tasks_from_data(data: dict[str, Any]) -> TasksFile:
    """Build a typed tasks document from already-validated data."""

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):  # pragma: no cover - guarded by validation
        raise ConfigError("tasks.json tasks must be an array")
    tasks: list[Task] = []
    for item in raw_tasks:
        if not isinstance(item, dict):  # pragma: no cover - guarded by validation
            raise ConfigError("tasks.json entries must be objects")
        extra = {key: value for key, value in item.items() if key not in KNOWN_TASK_KEYS}
        tasks.append(
            Task(
                id=str(item["id"]).strip(),
                title=str(item["title"]).strip(),
                status=str(item["status"]),
                depends_on=[str(value).strip() for value in item["depends_on"]],
                acceptance=[str(value).strip() for value in item["acceptance"]],
                started_at=item.get("started_at"),
                completed_at=item.get("completed_at"),
                blocked_reason=item.get("blocked_reason"),
                extra=extra,
            )
        )
    extra_doc = {
        key: value for key, value in data.items() if key not in {"schema_version", "tasks"}
    }
    return TasksFile(schema_version=SCHEMA_VERSION, tasks=tasks, extra=extra_doc)


def save_tasks(root: Path, slug: str, document: TasksFile) -> None:
    """Persist tasks atomically, preserving unknown metadata fields."""

    write_json(tasks_path(root, slug), document.to_dict())


def find_task(document: TasksFile, task_id: str) -> Task:
    for task in document.tasks:
        if task.id == task_id:
            return task
    raise ConfigError(
        f"task not found: {task_id!r}",
        hint="available tasks: " + ", ".join(task.id for task in document.tasks),
    )


def task_counts(document: TasksFile) -> dict[str, int]:
    counts = {status: 0 for status in TASK_STATUSES}
    for task in document.tasks:
        counts[task.status] = counts.get(task.status, 0) + 1
    counts["total"] = len(document.tasks)
    return counts


def all_done(document: TasksFile) -> bool:
    return bool(document.tasks) and all(task.status == "done" for task in document.tasks)


def dependency_error(document: TasksFile, task: Task) -> str | None:
    """Return an explanation when a task's dependencies are not done."""

    by_id = document.by_id()
    unfinished = [
        dependency
        for dependency in task.depends_on
        if dependency in by_id and by_id[dependency].status != "done"
    ]
    if not unfinished:
        return None
    return f"task {task.id!r} is blocked by unfinished dependencies: " + ", ".join(unfinished)


def next_task(document: TasksFile) -> Task | None:
    """Return the active task, or the first eligible todo task."""

    for task in document.tasks:
        if task.status == "in_progress":
            return task
    by_id = document.by_id()
    for task in document.tasks:
        if task.status != "todo":
            continue
        if all(by_id[dependency].status == "done" for dependency in task.depends_on):
            return task
    return None


def start_first_eligible(document: TasksFile, *, now: str) -> Task | None:
    """Start the first todo task whose dependencies are done.

    Returns ``None`` when a task is already in progress. Raises when nothing can
    be started and the plan is not complete.
    """

    for task in document.tasks:
        if task.status == "in_progress":
            return None
    if all_done(document):
        return None
    by_id = document.by_id()
    for task in document.tasks:
        if task.status != "todo":
            continue
        if all(by_id[dependency].status == "done" for dependency in task.depends_on):
            task.status = "in_progress"
            task.started_at = now
            task.completed_at = None
            task.blocked_reason = None
            return task
    blocked = [task.id for task in document.tasks if task.status == "blocked"]
    detail = f"blocked tasks: {', '.join(blocked)}" if blocked else "no todo task is eligible"
    raise CheckFailed(
        f"cannot start a task: {detail}",
        hint="resolve blocked tasks or finish dependencies first",
    )


def change_status(
    document: TasksFile,
    task_id: str,
    status: str,
    *,
    now: str,
    test_finished_at: str | None,
    reason: str | None = None,
) -> Task:
    """Apply the task-status rules and return the changed task.

    ``test_finished_at`` is the finish time of the latest passing test run, or
    ``None`` when no such run exists.
    """

    if status not in TASK_STATUSES:
        raise StateError(f"unknown task status: {status!r}")
    task = find_task(document, task_id)
    if task.status == status:
        return task
    if task.status == "done":
        raise StateError(
            f"task {task_id!r} is done; done tasks are terminal in this release",
            hint="add a new task for additional work",
        )
    if status == "in_progress":
        if task.status not in {"todo", "blocked"}:
            raise StateError(f"task {task_id!r} cannot move from {task.status!r} to 'in_progress'")
        error = dependency_error(document, task)
        if error is not None:
            raise StateError(error)
        if task.started_at is None:
            task.started_at = now
        task.completed_at = None
        task.blocked_reason = None
        task.status = "in_progress"
        return task
    if status == "blocked":
        if task.status not in {"todo", "in_progress"}:
            raise StateError(f"task {task_id!r} cannot move from {task.status!r} to 'blocked'")
        task.status = "blocked"
        task.blocked_reason = reason.strip() if reason and reason.strip() else None
        return task
    if status == "todo":
        if task.status not in {"blocked", "in_progress"}:
            raise StateError(f"task {task_id!r} cannot move from {task.status!r} to 'todo'")
        task.status = "todo"
        task.started_at = None
        task.completed_at = None
        task.blocked_reason = None
        return task
    if status == "done":
        if task.status != "in_progress":
            raise StateError(
                f"task {task_id!r} must be in_progress before it can be done "
                f"(current: {task.status!r})"
            )
        if not task.acceptance:
            raise CheckFailed(f"task {task_id!r} has no acceptance criteria")
        error = dependency_error(document, task)
        if error is not None:
            raise StateError(error)
        if task.started_at is None:
            raise StateError(
                f"task {task_id!r} has no start time; reset it to todo and start it again"
            )
        if test_finished_at is None:
            raise CheckFailed(
                f"cannot mark task {task_id!r} done: no passing test run is recorded",
                hint="run 'specter run SLUG --kind test --expect pass -- CMD' first",
            )
        started = parse_timestamp(task.started_at, field="task started_at")
        finished = parse_timestamp(test_finished_at, field="test finished_at")
        if finished < started:
            raise CheckFailed(
                f"cannot mark task {task_id!r} done: the passing test run finished "
                "before the task started",
                hint="run the test again after starting the task",
            )
        task.status = "done"
        task.completed_at = now
        task.blocked_reason = None
        return task
    raise StateError(f"unsupported task status: {status!r}")  # pragma: no cover


def _find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    """Return one dependency cycle as a path, or ``None``."""

    white, gray, black = 0, 1, 2
    colors = {node: white for node in graph}
    stack: list[str] = []
    positions: dict[str, int] = {}

    def visit(node: str) -> list[str] | None:
        colors[node] = gray
        positions[node] = len(stack)
        stack.append(node)
        for dependency in graph.get(node, []):
            if dependency not in colors:
                continue
            if colors[dependency] == gray:
                start = positions[dependency]
                return [*stack[start:], dependency]
            if colors[dependency] == white:
                found = visit(dependency)
                if found is not None:
                    return found
        stack.pop()
        positions.pop(node, None)
        colors[node] = black
        return None

    for node in graph:
        if colors[node] == white:
            found = visit(node)
            if found is not None:
                return found
    return None
