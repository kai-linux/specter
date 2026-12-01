"""Minimal GitHub CLI adapter.

The GitHub CLI (``gh``) is used only when explicitly executed; dry-run builds
the argv without spawning a process. It is not the default tracker.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from specter.handoff.base import HandoffError, WorkItem, issue_summary


def build_issue_argv(work_order: dict[str, Any], work_order_path: Path) -> list[str]:
    """Return the ``gh issue create`` argv for a work order."""

    work_order_id = str(work_order.get("work_order_id") or "")
    goal = str(work_order.get("goal") or "").strip()
    title = f"[{work_order_id}] {goal}"[:255]
    argv = [
        "gh",
        "issue",
        "create",
        "--title",
        title,
        "--body",
        issue_summary(work_order, work_order_path),
    ]
    handoff = work_order.get("handoff")
    labels = handoff.get("labels") if isinstance(handoff, dict) else None
    if isinstance(labels, list):
        for label in labels:
            argv.extend(["--label", str(label)])
    return argv


class GithubCliTracker:
    """Create issues with the ``gh`` CLI. Dry-run is the default."""

    def __init__(self, *, dry_run: bool = True, timeout_seconds: int = 30) -> None:
        self.dry_run = dry_run
        self.timeout_seconds = timeout_seconds
        self.last_argv: list[str] | None = None

    def create_item(self, work_order: dict[str, Any]) -> WorkItem:
        path = (
            Path(".specter") / "orders" / str(work_order.get("work_order_id")) / "work-order.json"
        )
        argv = build_issue_argv(work_order, path)
        self.last_argv = argv
        if self.dry_run:
            return WorkItem(key="DRY-RUN", url="dry-run://github/issue")
        try:
            result = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise HandoffError("the gh CLI is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise HandoffError("gh issue create timed out") from exc
        if result.returncode != 0:
            raise HandoffError(f"gh issue create failed with exit code {result.returncode}")
        url = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
        if not url.startswith("http"):
            raise HandoffError("gh issue create did not print an issue URL")
        return WorkItem(key=url.rsplit("/", 1)[-1], url=url)

    def comment(self, item: WorkItem, body: str) -> None:
        if self.dry_run:
            return
        result = subprocess.run(
            ["gh", "issue", "comment", item.key, "--body", body],
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            raise HandoffError(f"gh issue comment failed with exit code {result.returncode}")

    def get_status(self, item: WorkItem) -> str:
        if self.dry_run:
            return "DRY-RUN"
        result = subprocess.run(
            ["gh", "issue", "view", item.key, "--json", "state"],
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            raise HandoffError(f"gh issue view failed with exit code {result.returncode}")
        return result.stdout.strip() or "unknown"
