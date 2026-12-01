"""Code-host branch/PR planning. No branches or PRs are created here."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from specter.handoff.base import HandoffError, issue_summary

_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_DEFAULT_PATTERN = "feature/{work_order_id}"
_MAX_TITLE = 120


def branch_plan(work_order: dict[str, Any], work_order_path: Path) -> dict[str, str]:
    """Return the branch, base, title, and description the executor should use."""

    handoff = work_order.get("handoff")
    repository = work_order.get("repository")
    if not isinstance(handoff, dict) or not isinstance(repository, dict):
        raise HandoffError("work order is missing handoff or repository")

    work_order_id = work_order.get("work_order_id")
    if not isinstance(work_order_id, str) or not work_order_id:
        raise HandoffError("work order has no work_order_id")

    pattern = str(handoff.get("branch_pattern") or _DEFAULT_PATTERN)
    branch = pattern.format(work_order_id=work_order_id, id=work_order_id)
    if not _BRANCH_RE.fullmatch(branch) or ".." in branch or branch.startswith(("-", "/")):
        raise HandoffError(f"unsafe branch name: {branch!r}")

    base = repository.get("base_branch")
    if not isinstance(base, str) or not base:
        raise HandoffError("repository has no base_branch")

    goal = str(work_order.get("goal") or "").strip()
    title = f"[{work_order_id}] {goal}"[:_MAX_TITLE].rstrip()
    description = issue_summary(work_order, work_order_path)

    return {
        "branch": branch,
        "base": base,
        "title": title,
        "description": description,
        "provider": str(repository.get("provider") or "local"),
        "pr_target": str(handoff.get("pr_target") or base),
    }
