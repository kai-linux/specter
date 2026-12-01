"""High-level handoff orchestration shared by the CLI and tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from specter.audit import record_event
from specter.errors import CheckFailed, ConfigError
from specter.handoff.base import HandoffError, Tracker, WorkItem, marker_block
from specter.handoff.codehost import branch_plan
from specter.handoff.confluence import ConfluenceConfig, ConfluencePublisher
from specter.handoff.file import FileTracker
from specter.handoff.github import GithubCliTracker
from specter.handoff.jira import JiraConfig, JiraTracker
from specter.util import utc_now, write_json
from specter.work_order import (
    load_work_order,
    validate_work_order,
    verify_security_privacy_hash,
    verify_work_order_hash,
)


def run_handoff(
    repo: Path,
    work_order_path: Path,
    *,
    tracker_name: str | None = None,
    dry_run: bool = True,
    out: Path | None = None,
    comment: str | None = None,
    confluence: bool = False,
) -> dict[str, Any]:
    """Validate an order and create (or dry-run) its tracker handoff."""

    repo = repo.expanduser().resolve()
    if not repo.is_dir():
        raise ConfigError(f"repository is not a directory: {repo}")
    path = work_order_path.expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    try:
        relative = path.relative_to(repo)
    except ValueError as exc:
        raise ConfigError(f"work order must live inside the repository: {path}") from exc

    work_order = load_work_order(path)
    findings = validate_work_order(work_order, path=path)
    if findings:
        first = findings[0]
        raise CheckFailed(
            f"work order is invalid: {first['code']} at {first['path']}: {first['message']}"
        )
    verify_work_order_hash(work_order, repo)
    verify_security_privacy_hash(work_order)

    handoff = work_order.get("handoff")
    if not isinstance(handoff, dict):
        raise CheckFailed("work order has no handoff block")
    tracker_name = tracker_name or str(handoff.get("tracker") or "")
    if tracker_name not in ("jira", "github", "file"):
        raise ConfigError(f"unsupported tracker: {tracker_name!r}")

    order_directory = path.parent
    target = _target_directory(out, order_directory)

    try:
        tracker = _tracker(tracker_name, dry_run=dry_run, target=target)
    except HandoffError as exc:
        raise ConfigError(str(exc)) from exc

    work_order_id = str(work_order["work_order_id"])
    marker = marker_block(work_order, relative)
    plan = branch_plan(work_order, relative)

    effective_dry_run = dry_run and tracker_name != "file"
    try:
        item = tracker.create_item(work_order)
    except HandoffError as exc:
        raise ConfigError(str(exc)) from exc
    if comment:
        try:
            tracker.comment(item, comment)
        except HandoffError as exc:
            raise ConfigError(str(exc)) from exc

    page_url: str | None = None
    if confluence:
        try:
            page_url = _publish_confluence(work_order, relative, dry_run=dry_run)
        except HandoffError as exc:
            raise ConfigError(str(exc)) from exc

    record_path = _record_handoff(
        target,
        tracker_name=tracker_name,
        dry_run=effective_dry_run,
        item=item,
        marker=marker,
        plan=plan,
        work_order_id=work_order_id,
        page_url=page_url,
    )
    record_event(
        repo,
        "work_order.handed_off",
        {
            "work_order_id": work_order_id,
            "tracker": tracker_name,
            "item_key": item.key,
            "item_url": item.url,
            "dry_run": effective_dry_run,
            "spec_hash": work_order["approval"]["spec_hash"],
            "security_privacy_hash": work_order["approval"]["security_privacy_hash"],
        },
    )
    return {
        "tracker": tracker_name,
        "dry_run": effective_dry_run,
        "work_order_id": work_order_id,
        "item": {"key": item.key, "url": item.url},
        "marker": marker,
        "branch_plan": plan,
        "confluence_url": page_url,
        "record_path": record_path,
        "payload": getattr(tracker, "last_payload", None) or getattr(tracker, "last_argv", None),
    }


def _tracker(name: str, *, dry_run: bool, target: Path) -> Tracker:
    if name == "file":
        return FileTracker(target)
    if name == "jira":
        return JiraTracker(JiraConfig.from_env(), dry_run=dry_run)
    return GithubCliTracker(dry_run=dry_run)


def _target_directory(out: Path | None, order_directory: Path) -> Path:
    if out is None:
        return order_directory
    target = out.expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    return target.resolve()


def _publish_confluence(work_order: dict[str, Any], path: Path, *, dry_run: bool) -> str:
    config = ConfluenceConfig.from_env()
    publisher = ConfluencePublisher(config, dry_run=dry_run)
    return publisher.publish(work_order, path)


def _record_handoff(
    target: Path,
    *,
    tracker_name: str,
    dry_run: bool,
    item: WorkItem,
    marker: str,
    plan: dict[str, str],
    work_order_id: str,
    page_url: str | None,
) -> Path | None:
    if tracker_name == "file":
        return target / "handoff.json"
    if dry_run:
        return None
    target.mkdir(parents=True, exist_ok=True)
    record_path = target / "handoff.json"
    write_json(
        record_path,
        {
            "tracker": tracker_name,
            "work_order_id": work_order_id,
            "item": {"key": item.key, "url": item.url},
            "marker": marker,
            "branch_plan": plan,
            "confluence_url": page_url,
            "handed_off_at": utc_now(),
            "dry_run": False,
        },
    )
    return record_path
