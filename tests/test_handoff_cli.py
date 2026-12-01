"""The ``specter handoff`` command and its dry-run behaviour."""

from __future__ import annotations

import json
from pathlib import Path

from tests.support import (
    assert_code,
    assert_ok,
    json_stdout,
    prepare_approved,
    run_cli,
)

COMPILE_ARGS = (
    "--owner",
    "kai",
    "--repository",
    "https://bitbucket.example.com/scm/proj/sample.git",
    "--base-branch",
    "main",
)


def compiled_order(tmp_path: Path, tracker: str = "file") -> Path:
    prepare_approved(tmp_path)
    payload = json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "compile",
                "--feature",
                "add-discount",
                *COMPILE_ARGS,
                "--tracker",
                tracker,
                *("--project-key", "PROJ") if tracker == "jira" else (),
                "--json",
            )
        )
    )
    return tmp_path / payload["work_order_path"]


JIRA_ENV = {
    "JIRA_BASE_URL": "https://jira.example",
    "JIRA_EMAIL": "owner@example.com",
    "JIRA_API_TOKEN": "not-a-real-jira-token",
}


def test_file_handoff_writes_issue_and_record(tmp_path: Path) -> None:
    order = compiled_order(tmp_path)

    payload = json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "handoff",
                "--work-order",
                str(order),
                "--repo",
                str(tmp_path),
                "--tracker",
                "file",
                "--json",
            )
        )
    )

    assert payload["dry_run"] is False  # the file adapter writes locally
    assert payload["tracker"] == "file"
    assert payload["item"]["key"].startswith("file:")
    record = json.loads((order.parent / "handoff.json").read_text(encoding="utf-8"))
    assert record["work_order_id"] == payload["work_order_id"]
    assert "specter-work-order" in record["marker"]
    assert (order.parent / "issue.md").is_file()


def test_jira_dry_run_builds_a_payload_with_the_pointer(tmp_path: Path) -> None:
    order = compiled_order(tmp_path, tracker="jira")

    payload = json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "handoff",
                "--work-order",
                str(order),
                "--repo",
                str(tmp_path),
                "--tracker",
                "jira",
                "--json",
                extra_env=JIRA_ENV,
            )
        )
    )

    assert payload["dry_run"] is True
    assert payload["item"]["key"] == "DRY-RUN"
    description = payload["payload"]["fields"]["description"]
    assert "```specter-work-order" in description
    assert payload["work_order_id"] in description
    assert JIRA_ENV["JIRA_API_TOKEN"] not in json.dumps(payload)


def test_jira_missing_configuration_is_a_usage_error(tmp_path: Path) -> None:
    order = compiled_order(tmp_path, tracker="jira")

    result = assert_code(
        run_cli(
            tmp_path,
            "handoff",
            "--work-order",
            str(order),
            "--repo",
            str(tmp_path),
            "--tracker",
            "jira",
            "--json",
            extra_env={"JIRA_BASE_URL": "https://jira.example"},
        ),
        2,
    )

    error = json.loads(result.stdout)
    assert "JIRA_EMAIL" in error["error"]["message"]
    assert "not-a-real" not in json.dumps(error)


def test_handoff_refuses_a_tampered_artifact(tmp_path: Path) -> None:
    order = compiled_order(tmp_path)
    work_order = json.loads(order.read_text(encoding="utf-8"))
    brief = tmp_path / work_order["artifacts"]["brief"]
    brief.write_text(brief.read_text(encoding="utf-8") + "\ntampered\n", encoding="utf-8")

    result = assert_code(
        run_cli(
            tmp_path,
            "handoff",
            "--work-order",
            str(order),
            "--repo",
            str(tmp_path),
            "--tracker",
            "file",
        ),
        1,
    )

    assert "hash mismatch" in result.stderr


def test_handoff_refuses_an_order_outside_the_repository(tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()

    result = assert_code(
        run_cli(
            repo,
            "handoff",
            "--work-order",
            str(outside),
            "--repo",
            str(repo),
            "--tracker",
            "file",
        ),
        2,
    )

    assert "inside the repository" in result.stderr


def test_confluence_dry_run_returns_a_page_url(tmp_path: Path) -> None:
    order = compiled_order(tmp_path)
    env = {
        "CONFLUENCE_BASE_URL": "https://confluence.example",
        "CONFLUENCE_EMAIL": "owner@example.com",
        "CONFLUENCE_API_TOKEN": "not-a-real-confluence-token",
        "CONFLUENCE_SPACE": "ENG",
    }

    payload = json_stdout(
        assert_ok(
            run_cli(
                tmp_path,
                "handoff",
                "--work-order",
                str(order),
                "--repo",
                str(tmp_path),
                "--tracker",
                "file",
                "--confluence",
                "--json",
                extra_env=env,
            )
        )
    )

    assert payload["confluence_url"] == "dry-run://confluence/page"
