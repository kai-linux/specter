"""Handoff adapter tests: no network, no live tracker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from specter.handoff import (
    ConfluenceConfig,
    ConfluencePublisher,
    FileTracker,
    HandoffError,
    JiraConfig,
    JiraTracker,
    branch_plan,
    build_page,
    issue_summary,
    marker_block,
)


def example_work_order() -> dict:
    path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "work-order.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_marker_block_is_fenced_and_hashed() -> None:
    work_order = example_work_order()
    marker = marker_block(work_order, Path(".specter/orders/wo-20261201-refunds/work-order.json"))
    assert marker.startswith("```specter-work-order\n")
    assert marker.endswith("\n```")
    payload = json.loads(marker.split("\n")[1])
    assert payload["id"] == "wo-20261201-refunds"
    assert payload["sha256"] == work_order["approval"]["spec_hash"]


def test_issue_summary_contains_acceptance_and_pointer() -> None:
    work_order = example_work_order()
    summary = issue_summary(work_order, Path(".specter/orders/wo-20261201-refunds/work-order.json"))
    assert "AC-1" in summary
    assert "Non-goals" in summary
    assert "```specter-work-order" in summary


def test_file_tracker_writes_dry_run_item(tmp_path: Path) -> None:
    work_order = example_work_order()
    tracker = FileTracker(tmp_path / "out")
    item = tracker.create_item(work_order)

    assert item.key.startswith("file:")
    assert (tmp_path / "out" / "issue.md").is_file()
    assert (tmp_path / "out" / "handoff.json").is_file()
    record = json.loads((tmp_path / "out" / "handoff.json").read_text(encoding="utf-8"))
    assert record["work_order_id"] == "wo-20261201-refunds"
    assert "specter-work-order" in record["marker"]


def test_jira_config_requires_all_environment_values() -> None:
    with pytest.raises(HandoffError, match="JIRA_BASE_URL"):
        JiraConfig.from_env({})
    with pytest.raises(HandoffError, match="JIRA_API_TOKEN"):
        JiraConfig.from_env({"JIRA_BASE_URL": "https://jira.example", "JIRA_EMAIL": "a@b"})


def test_jira_dry_run_payload_contains_pointer() -> None:
    config = JiraConfig(base_url="https://jira.example", email="a@b", token="not-a-" + "real-token")
    tracker = JiraTracker(config, dry_run=True)
    item = tracker.create_item(example_work_order())

    assert item.key == "DRY-RUN"
    assert tracker.last_payload is not None
    description = tracker.last_payload["fields"]["description"]
    assert "```specter-work-order" in description
    assert "AC-1" in description
    assert "not-a-real-token" not in json.dumps(tracker.last_payload)
    assert "not-a-real-token" not in repr(config)


def test_confluence_dry_run_page_contains_spec() -> None:
    config = ConfluenceConfig(
        base_url="https://confluence.example",
        email="a@b",
        token="not-a-" + "real-token",
        space="ENG",
    )
    page = build_page(
        example_work_order(),
        Path(".specter/orders/wo-20261201-refunds/work-order.json"),
        config,
    )
    assert page["title"] == "Specter spec: refunds"
    assert "AC-1" in page["body"]["storage"]["value"]
    publisher = ConfluencePublisher(config, dry_run=True)
    assert (
        publisher.publish(
            example_work_order(),
            Path(".specter/orders/wo-20261201-refunds/work-order.json"),
        )
        == "dry-run://confluence/page"
    )


def test_branch_plan_uses_pattern_and_base() -> None:
    plan = branch_plan(
        example_work_order(),
        Path(".specter/orders/wo-20261201-refunds/work-order.json"),
    )
    assert plan["branch"] == "feature/wo-20261201-refunds"
    assert plan["base"] == "main"
    assert plan["provider"] == "bitbucket"
    assert "specter-work-order" in plan["description"]


def test_branch_plan_rejects_unsafe_pattern() -> None:
    work_order = example_work_order()
    work_order["handoff"]["branch_pattern"] = "../{work_order_id}"
    with pytest.raises(HandoffError, match="unsafe branch"):
        branch_plan(work_order, Path("work-order.json"))
