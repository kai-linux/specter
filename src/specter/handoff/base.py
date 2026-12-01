"""Tracker handoff primitives.

A work order stays the source of truth. The tracker item is a short human summary
plus a fenced pointer to the work-order file and its spec hash.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class HandoffError(RuntimeError):
    """A tracker operation could not be completed safely."""


@dataclass(frozen=True)
class WorkItem:
    key: str
    url: str


class Tracker(Protocol):
    def create_item(self, work_order: dict[str, Any]) -> WorkItem: ...
    def comment(self, item: WorkItem, body: str) -> None: ...
    def get_status(self, item: WorkItem) -> str: ...


def marker_block(work_order: dict[str, Any], work_order_path: Path) -> str:
    """Return the tracker-safe pointer block."""

    approval = work_order.get("approval")
    if not isinstance(approval, dict):
        raise HandoffError("work order has no approval object")
    spec_hash = approval.get("spec_hash")
    if not isinstance(spec_hash, str):
        raise HandoffError("work order has no approval.spec_hash")
    work_order_id = work_order.get("work_order_id")
    if not isinstance(work_order_id, str):
        raise HandoffError("work order has no work_order_id")

    pointer = {
        "id": work_order_id,
        "path": work_order_path.as_posix(),
        "sha256": spec_hash,
    }
    payload = json.dumps(pointer, sort_keys=True, separators=(",", ":"))
    return f"```specter-work-order\n{payload}\n```"


def _string_list(work_order: dict[str, Any], key: str) -> list[str]:
    value = work_order.get(key)
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def issue_summary(work_order: dict[str, Any], work_order_path: Path) -> str:
    """Human-readable tracker description with the machine-readable pointer."""

    goal = str(work_order.get("goal") or "").strip()
    lines = [f"## Goal\n\n{goal}", "", "## Acceptance criteria", ""]
    criteria = work_order.get("acceptance_criteria")
    if isinstance(criteria, list):
        for criterion in criteria:
            if not isinstance(criterion, dict):
                continue
            criterion_id = str(criterion.get("id") or "")
            statement = str(criterion.get("statement") or "").strip()
            lines.append(f"- **{criterion_id}** — {statement}")

    non_goals = _string_list(work_order, "non_goals")
    if non_goals:
        lines.extend(["", "## Non-goals", ""])
        lines.extend(f"- {item}" for item in non_goals)

    constraints = _string_list(work_order, "constraints")
    if constraints:
        lines.extend(["", "## Constraints", ""])
        lines.extend(f"- {item}" for item in constraints)

    lines.extend(["", "## Work order", "", marker_block(work_order, work_order_path)])
    return "\n".join(lines).strip() + "\n"
