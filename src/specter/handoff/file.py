"""Offline file tracker used by tests and dry runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from specter.handoff.base import HandoffError, WorkItem, issue_summary, marker_block


class FileTracker:
    """Write a tracker item to disk without network access."""

    def __init__(self, target: Path) -> None:
        self.target = target

    def create_item(self, work_order: dict[str, Any]) -> WorkItem:
        work_order_id = work_order.get("work_order_id")
        if not isinstance(work_order_id, str) or not work_order_id:
            raise HandoffError("work order has no work_order_id")

        self.target.mkdir(parents=True, exist_ok=True)
        work_order_path = Path(".specter") / "orders" / work_order_id / "work-order.json"
        issue_path = self.target / "issue.md"
        record_path = self.target / "handoff.json"

        issue_path.write_text(issue_summary(work_order, work_order_path), encoding="utf-8")
        record = {
            "tracker": "file",
            "work_order_id": work_order_id,
            "work_order_path": work_order_path.as_posix(),
            "marker": marker_block(work_order, work_order_path),
            "item": {"key": f"file:{work_order_id}", "url": issue_path.as_posix()},
        }
        record_path.write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return WorkItem(key=f"file:{work_order_id}", url=issue_path.as_posix())

    def comment(self, item: WorkItem, body: str) -> None:
        self.target.mkdir(parents=True, exist_ok=True)
        with (self.target / "comments.md").open("a", encoding="utf-8") as handle:
            handle.write(f"\n## {item.key}\n\n{body.strip()}\n")

    def get_status(self, item: WorkItem) -> str:
        return "open"
