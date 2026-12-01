"""Compile a local feature spec into an approved work order.

This is the bridge from the local ``specter`` workflow to the public contract
layer. It reads the feature's ``brief.md``, ``design.md``, and ``tasks.json``,
extracts acceptance criteria and the test plan, and writes an immutable order
under ``.specter/orders/``. It never calls a model, the network, or git.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from specter.audit import record_event
from specter.config import load_config
from specter.errors import CheckFailed, ConfigError
from specter.paths import feature_dir, validate_slug
from specter.state import load_state
from specter.util import atomic_write_text, ensure_private_dir, sha256_bytes, write_json
from specter.work_order import (
    CODE_HOSTS,
    TRACKERS,
    compute_security_privacy_hash,
    compute_spec_hash_from_contents,
    validate_work_order,
)

EXECUTION_DEFAULT: dict[str, Any] = {
    "adapter": "agent-os",
    "runner": "opencode",
    "agent": "builder",
    "timeout_seconds": 3600,
    "worktree_required": True,
}
TEST_PATH_RE = re.compile(r"(?:^|\s)((?:tests?|spec)/[A-Za-z0-9_./-]+\.py)(?=::|\s|$)")
EARS_RE = re.compile(r"\b(WHEN|IF|WHILE|WHERE)\b.+\bSHALL\b", re.IGNORECASE)
GHERKIN_RE = re.compile(r"\bGiven\b.+\bWhen\b.+\bThen\b", re.IGNORECASE)


def compile_feature(
    root: Path,
    *,
    feature: str,
    owner: str,
    repository: str,
    base_branch: str,
    tracker: str,
    approved_by: str | None = None,
    project_key: str | None = None,
    issue_type: str = "Task",
    labels: list[str] | None = None,
    components: list[str] | None = None,
    code_host: str | None = None,
    branch_pattern: str | None = None,
    pr_target: str | None = None,
    confluence_space: str | None = None,
    page_title: str | None = None,
    out: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Compile ``feature`` into a work order and return a summary."""

    root = root.resolve()
    validate_slug(feature)
    if tracker not in TRACKERS:
        raise ConfigError(f"unsupported tracker: {tracker!r}")
    if code_host is not None and code_host not in CODE_HOSTS:
        raise ConfigError(f"unsupported code host: {code_host!r}")
    if tracker == "jira" and not project_key:
        raise ConfigError("--project-key is required when --tracker is jira")

    directory = feature_dir(root, feature)
    brief_text = _read_text(directory / "brief.md", "brief.md")
    design_text = _read_text(directory / "design.md", "design.md")
    tasks_text = _read_text(directory / "tasks.json", "tasks.json")

    state = load_state(root, feature)
    approval = _approval_for(state, owner, approved_by)
    config = load_config(root)

    criteria = acceptance_criteria(brief_text)
    commands = test_plan_commands(config, criteria)
    goal = goal_from_brief(brief_text)
    non_goals = section_bullets(brief_text, "Non-goals")
    constraints = section_bullets(brief_text, "Constraints")
    if not non_goals:
        raise CheckFailed("brief.md has no non-goals; the work order requires at least one")
    if not constraints:
        raise CheckFailed("brief.md has no constraints; the work order requires at least one")

    created_at = state.created_at
    work_order_id = _work_order_id(created_at, feature)
    test_plan = {
        "commands": commands,
        "red_green_required": True,
        "acceptance_map": [
            {
                "criterion": criterion["id"],
                "commands": [commands[0]["id"]],
                **({"test_paths": criterion["_test_paths"]} if criterion["_test_paths"] else {}),
            }
            for criterion in criteria
        ],
    }
    for criterion in criteria:
        criterion.pop("_test_paths", None)

    host = code_host or _infer_code_host(repository)
    repository_block = _repository_block(repository, host, base_branch)
    handoff = _handoff_block(
        tracker=tracker,
        project_key=project_key,
        issue_type=issue_type,
        labels=labels,
        components=components,
        code_host=host,
        branch_pattern=branch_pattern,
        pr_target=pr_target,
        confluence_space=confluence_space,
        page_title=page_title,
        base_branch=base_branch,
    )

    order_directory = _order_directory(root, work_order_id, out)
    relative_order = order_directory.relative_to(root).as_posix()
    artifacts = {
        "brief": ("brief.md", brief_text.encode("utf-8")),
        "design": ("design.md", design_text.encode("utf-8")),
        "tasks": ("tasks.json", tasks_text.encode("utf-8")),
        "test_plan": ("test-plan.json", _json_bytes(test_plan)),
    }
    work_order: dict[str, Any] = {
        "schema_version": 1,
        "work_order_id": work_order_id,
        "created_at": created_at,
        "source": {"kind": "intent", "ref": feature},
        "owner": {"name": owner},
        "repository": repository_block,
        "goal": goal,
        "non_goals": non_goals,
        "constraints": constraints,
        "acceptance_criteria": criteria,
        "test_plan": test_plan,
        "risks": [],
        "security_privacy": [],
        "handoff": handoff,
        "execution": dict(EXECUTION_DEFAULT),
        "approval": {
            "by": approval["by"],
            "at": approval["at"],
            "spec_hash": "sha256:" + "0" * 64,
            "security_privacy_hash": "sha256:" + "0" * 64,
            "hash_algorithm": "sha256",
        },
        "artifacts": {
            name: f"{relative_order}/{filename}"
            for name, (filename, _contents) in artifacts.items()
        },
    }

    spec_hash = compute_spec_hash_from_contents(
        work_order, {name: contents for name, (_filename, contents) in artifacts.items()}
    )
    security_privacy_hash = compute_security_privacy_hash(work_order)
    work_order["approval"]["spec_hash"] = spec_hash
    work_order["approval"]["security_privacy_hash"] = security_privacy_hash

    findings = validate_work_order(work_order)
    if findings:
        first = findings[0]
        raise CheckFailed(
            "compiled work order is invalid: "
            f"{first['code']} at {first['path']}: {first['message']}",
            hint="fix the brief, design, tasks, or compile flags and try again",
        )

    if order_directory.exists() and not force:
        raise ConfigError(
            f"order already exists: {order_directory}",
            hint="pass --force to rewrite it, or choose a different --out",
        )
    ensure_private_dir(order_directory)
    for filename, contents in artifacts.values():
        atomic_write_text(order_directory / filename, contents.decode("utf-8"))
    write_json(order_directory / "spec-bundle.json", _spec_bundle(work_order, artifacts))
    write_json(order_directory / "work-order.json", work_order)
    record_event(
        root,
        "work_order.approved",
        {
            "work_order_id": work_order_id,
            "spec_hash": spec_hash,
            "security_privacy_hash": security_privacy_hash,
            "by": approval["by"],
            "source": "compile",
        },
    )

    return {
        "work_order_id": work_order_id,
        "order_directory": order_directory,
        "work_order_path": order_directory / "work-order.json",
        "spec_hash": spec_hash,
        "security_privacy_hash": security_privacy_hash,
        "acceptance_criteria": len(criteria),
        "commands": len(commands),
    }


def acceptance_criteria(brief_text: str) -> list[dict[str, Any]]:
    """Extract acceptance criteria from the brief's acceptance section."""

    statements = section_bullets(brief_text, "Acceptance criteria")
    if not statements:
        raise CheckFailed("brief.md has no acceptance criteria to compile")
    criteria: list[dict[str, Any]] = []
    for index, statement in enumerate(statements, start=1):
        test_paths = _test_paths_in(statement)
        criteria.append(
            {
                "id": f"AC-{index}",
                "statement": statement,
                "format": _ac_format(statement),
                "priority": "must",
                "verification": {"kind": "command", "ref": "cmd-test"},
                "_test_paths": test_paths,
            }
        )
    return criteria


def goal_from_brief(brief_text: str) -> str:
    """Return a one-paragraph goal from the brief's problem section."""

    problem = " ".join(_paragraphs(section_body(brief_text, "Problem")))
    if len(problem) >= 20:
        return problem
    goals = section_bullets(brief_text, "Goals")
    if goals:
        candidate = " ".join(goals[0].split())
        if len(candidate) >= 20:
            return candidate
    raise CheckFailed("brief.md problem section is too short to use as the work-order goal")


def test_plan_commands(config: Any, criteria: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build argv-only test commands from the project configuration."""

    commands = [
        {
            "id": "cmd-test",
            "argv": list(config.test_command),
            "timeout_seconds": config.timeout_seconds,
            "expect": "pass",
        }
    ]
    lint = getattr(config, "lint_command", None)
    if lint:
        commands.append(
            {
                "id": "cmd-lint",
                "argv": list(lint),
                "timeout_seconds": min(config.timeout_seconds, 600),
                "expect": "pass",
            }
        )
    return commands


def section_body(markdown: str, name: str) -> str:
    """Return the body of a level-2 Markdown section, case-insensitively."""

    lines = markdown.splitlines()
    wanted = name.casefold()
    start: int | None = None
    for index, line in enumerate(lines):
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match and match.group(1).casefold() == wanted:
            start = index + 1
            break
    if start is None:
        return ""
    end = len(lines)
    for index in range(start, len(lines)):
        if re.match(r"^#{1,2}\s+", lines[index]):
            end = index
            break
    return "\n".join(lines[start:end]).strip()


def section_bullets(markdown: str, name: str) -> list[str]:
    """Return bullet or numbered items from a section, stripping HTML comments."""

    body = re.sub(r"<!--.*?-->", "", section_body(markdown, name), flags=re.DOTALL)
    items: list[str] = []
    current: list[str] | None = None
    for line in body.splitlines():
        match = re.match(r"^\s*(?:[-*]|\d+[.)])\s+(.*)$", line)
        if match:
            if current is not None:
                items.append(" ".join(current).strip())
            current = [match.group(1).strip()]
        elif current is not None and line.strip():
            current.append(line.strip())
        elif not line.strip() and current is not None:
            items.append(" ".join(current).strip())
            current = None
    if current is not None:
        items.append(" ".join(current).strip())
    return [item for item in items if item]


def _paragraphs(text: str) -> list[str]:
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    blocks = [block.strip() for block in re.split(r"\n\s*\n", cleaned)]
    return [block for block in blocks if block]


def _ac_format(statement: str) -> str:
    if EARS_RE.search(statement):
        return "ears"
    if GHERKIN_RE.search(statement):
        return "gherkin"
    return "plain"


def _test_paths_in(statement: str) -> list[str]:
    return sorted({match.group(1) for match in TEST_PATH_RE.finditer(statement)})


def _read_text(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(
            f"{label} is missing; run the local check commands first: {path}"
        ) from exc
    except OSError as exc:
        raise ConfigError(f"could not read {label} at {path}: {exc}") from exc


def _approval_for(state: Any, owner: str, approved_by: str | None) -> dict[str, str]:
    approval = state.approvals.get("build")
    if approval is None:
        raise CheckFailed(
            "the local feature has no build approval; approve the spec before compiling",
            hint="run 'specter approve <slug> --gate build --by NAME' first",
        )
    return {"by": approved_by or approval.by or owner, "at": approval.at}


def _work_order_id(created_at: str, feature: str) -> str:
    date = created_at[:10].replace("-", "")
    if not re.fullmatch(r"\d{8}", date):
        raise ConfigError(f"feature created_at is not a timestamp: {created_at!r}")
    slug = re.sub(r"[^a-z0-9-]+", "-", feature.lower()).strip("-")
    slug = slug[:52].rstrip("-")
    return f"wo-{date}-{slug}"


def _order_directory(root: Path, work_order_id: str, out: Path | None) -> Path:
    default = root / ".specter" / "orders" / work_order_id
    if out is None:
        return default
    candidate = Path(out).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    orders = (root / ".specter" / "orders").resolve()
    try:
        resolved.relative_to(orders)
    except ValueError as exc:
        raise ConfigError(f"--out must stay under {orders}: {resolved}") from exc
    if resolved.name != work_order_id:
        raise ConfigError(
            f"--out directory name must match the work order id: {work_order_id}",
            hint=f"use --out .specter/orders/{work_order_id}",
        )
    return resolved


def _infer_code_host(repository: str) -> str:
    host = urlparse(repository).netloc.casefold()
    if "github" in host:
        return "github"
    if "bitbucket" in host:
        return "bitbucket"
    return "local"


def _repository_block(repository: str, host: str, base_branch: str) -> dict[str, Any]:
    block: dict[str, Any] = {"provider": host, "base_branch": base_branch}
    parsed = urlparse(repository)
    if parsed.scheme and parsed.netloc:
        block["url"] = repository
        segments = [segment for segment in parsed.path.split("/") if segment]
        if len(segments) >= 2:
            block["project"] = segments[-2]
            block["slug"] = segments[-1].removesuffix(".git")
    else:
        block["slug"] = Path(repository).name or "repository"
    return block


def _handoff_block(
    *,
    tracker: str,
    project_key: str | None,
    issue_type: str,
    labels: list[str] | None,
    components: list[str] | None,
    code_host: str,
    branch_pattern: str | None,
    pr_target: str | None,
    confluence_space: str | None,
    page_title: str | None,
    base_branch: str,
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "tracker": tracker,
        "issue_type": issue_type,
        "code_host": code_host,
        "branch_pattern": branch_pattern or "feature/{work_order_id}",
        "pr_target": pr_target or base_branch,
    }
    if project_key:
        block["project_key"] = project_key
    if labels:
        block["labels"] = labels
    if components:
        block["components"] = components
    if confluence_space:
        block["confluence_space"] = confluence_space
    if page_title:
        block["page_title"] = page_title
    return block


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _spec_bundle(
    work_order: dict[str, Any], artifacts: dict[str, tuple[str, bytes]]
) -> dict[str, Any]:
    bundle: dict[str, Any] = {
        "schema_version": 1,
        "work_order_id": work_order["work_order_id"],
        "goal": work_order["goal"],
        "non_goals": work_order["non_goals"],
        "acceptance_criteria": work_order["acceptance_criteria"],
        "test_plan": work_order["test_plan"],
        "artifacts": {
            name: f"sha256:{sha256_bytes(contents)}"
            for name, (_filename, contents) in sorted(artifacts.items())
        },
    }
    return bundle
