"""Verification: approvals, tasks, review, fresh commands, and evidence."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from specter.config import Config
from specter.errors import CheckFailed, ConfigError, StateError
from specter.evidence import (
    build_run_evidence,
    build_verification_evidence,
    write_run_evidence,
    write_verification_evidence,
)
from specter.paths import FEATURE_FILE_NAMES, ensure_within, feature_dir
from specter.redact import scan_for_secrets
from specter.review import ReviewOutcome, inspect_review
from specter.runner import run_command
from specter.state import load_state, save_state, transition
from specter.tasks import TasksFile, all_done, load_tasks, task_counts
from specter.util import utc_now


@dataclass
class VerificationOutcome:
    """The result of a verification pass."""

    result: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    stage_before: str = ""
    stage_after: str = ""
    reason: str | None = None
    run_ids: list[str] = field(default_factory=list)
    evidence_path: Path | None = None
    log_path: Path | None = None
    already_verified: bool = False

    @property
    def passed(self) -> bool:
        return self.result == "pass"


def run_verification(root: Path, config: Config, slug: str) -> VerificationOutcome:
    """Run every verification check and set the stage accordingly.

    Failures block the feature with a reason. Success requires fresh command
    runs, a valid blocker-free review, valid completed tasks, and both
    approvals; existing logs are never treated as proof.
    """

    state = load_state(root, slug)
    if state.stage == "verified":
        return VerificationOutcome(
            result="pass",
            checks=[
                {
                    "id": "already_verified",
                    "ok": True,
                    "detail": "feature is already verified; no checks were re-run",
                }
            ],
            stage_before="verified",
            stage_after="verified",
            already_verified=True,
        )
    if state.stage == "blocked":
        raise StateError(
            "cannot verify a blocked feature",
            hint=f"run 'specter unblock {slug} --reason ...' first",
        )
    if state.stage not in {"building", "built"}:
        raise StateError(
            f"verification requires stage 'building' or 'built' (current: {state.stage!r})",
            hint="finish the plan, approvals, and build first",
        )

    started_at = utc_now()
    started_monotonic = time.monotonic()
    stage_before = state.stage
    checks: list[dict[str, Any]] = []
    run_ids: list[str] = []

    design_approval = state.approvals.get("design")
    build_approval = state.approvals.get("build")
    checks.append(
        {
            "id": "design_approval",
            "ok": design_approval is not None,
            "detail": (
                f"approved by {design_approval.by} at {design_approval.at}"
                if design_approval is not None
                else "design approval is missing"
            ),
        }
    )
    checks.append(
        {
            "id": "build_approval",
            "ok": build_approval is not None,
            "detail": (
                f"approved by {build_approval.by} at {build_approval.at}"
                if build_approval is not None
                else "build approval is missing"
            ),
        }
    )

    tasks_document: TasksFile | None = None
    tasks_error: str | None = None
    try:
        tasks_document = load_tasks(root, slug)
    except (CheckFailed, ConfigError) as exc:
        tasks_error = exc.message
    checks.append(
        {
            "id": "tasks_valid",
            "ok": tasks_error is None,
            "detail": "tasks.json is valid" if tasks_error is None else tasks_error,
        }
    )
    if tasks_document is not None:
        counts = task_counts(tasks_document)
        done = all_done(tasks_document)
        checks.append(
            {
                "id": "tasks_done",
                "ok": done,
                "detail": (
                    "all tasks are done"
                    if done
                    else f"{counts['done']} of {counts['total']} tasks are done"
                ),
            }
        )
    else:
        checks.append(
            {
                "id": "tasks_done",
                "ok": False,
                "detail": "cannot check task completion because tasks.json is invalid",
            }
        )

    review = inspect_review(root, slug)
    checks.extend(_review_checks(review))

    containment_ok, containment_detail = _check_containment(root, slug)
    checks.append({"id": "path_containment", "ok": containment_ok, "detail": containment_detail})

    if containment_ok:
        test_check, test_run_id = _run_and_record(
            root,
            config,
            slug,
            kind="test",
            command=config.test_command,
        )
        checks.append(test_check)
        if test_run_id is not None:
            run_ids.append(test_run_id)
        if config.lint_command is not None:
            lint_check, lint_run_id = _run_and_record(
                root,
                config,
                slug,
                kind="lint",
                command=config.lint_command,
            )
            checks.append(lint_check)
            if lint_run_id is not None:
                run_ids.append(lint_run_id)
        else:
            checks.append(
                {
                    "id": "lint_run",
                    "ok": True,
                    "detail": "lint is not configured (skipped)",
                }
            )
    else:
        checks.append(
            {
                "id": "test_run",
                "ok": False,
                "detail": "test run skipped because the feature path is not contained",
            }
        )
        checks.append(
            {
                "id": "lint_run",
                "ok": False,
                "detail": "lint run skipped because the feature path is not contained",
            }
        )

    secret_findings = _scan_feature_secrets(root, slug)
    checks.append(
        {
            "id": "secret_scan",
            "ok": not secret_findings,
            "detail": (
                "no known secret patterns found in feature artifacts"
                if not secret_findings
                else "secret patterns found: " + ", ".join(secret_findings[:10])
            ),
        }
    )

    failed = [check["id"] for check in checks if not check["ok"]]
    finished_at = utc_now()
    duration_ms = max(0, int((time.monotonic() - started_monotonic) * 1000))

    if failed:
        reason = "verification failed: " + ", ".join(failed)
        if len(reason) > 1000:
            reason = reason[:997] + "..."
        transition(state, "blocked", reason=reason)
        save_state(root, state)
        evidence = build_verification_evidence(
            root,
            slug,
            checks=checks,
            result="fail",
            stage_before=stage_before,
            stage_after="blocked",
            reason=reason,
            run_ids=run_ids,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
        )
        evidence_path, log_path = write_verification_evidence(root, slug, evidence, checks)
        return VerificationOutcome(
            result="fail",
            checks=checks,
            stage_before=stage_before,
            stage_after="blocked",
            reason=reason,
            run_ids=run_ids,
            evidence_path=evidence_path,
            log_path=log_path,
        )

    if state.stage == "building":
        # A fresh green test plus all done tasks fulfils the table's built
        # condition. Both transitions are legal and recorded.
        transition(state, "built")
    transition(state, "verified")
    save_state(root, state)
    evidence = build_verification_evidence(
        root,
        slug,
        checks=checks,
        result="pass",
        stage_before=stage_before,
        stage_after="verified",
        reason=None,
        run_ids=run_ids,
        started_at=started_at,
        finished_at=finished_at,
        duration_ms=duration_ms,
    )
    evidence_path, log_path = write_verification_evidence(root, slug, evidence, checks)
    return VerificationOutcome(
        result="pass",
        checks=checks,
        stage_before=stage_before,
        stage_after="verified",
        reason=None,
        run_ids=run_ids,
        evidence_path=evidence_path,
        log_path=log_path,
    )


def _review_checks(review: ReviewOutcome) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    checks.append(
        {
            "id": "review_present",
            "ok": review.present,
            "detail": "review.json exists" if review.present else "review.json is missing",
        }
    )
    checks.append(
        {
            "id": "review_valid",
            "ok": review.valid,
            "detail": (
                "review.json is valid"
                if review.valid
                else (review.issues[0] if review.issues else "review.json is invalid")
            ),
        }
    )
    blocker_codes = [str(finding.get("code")) for finding in review.blockers]
    checks.append(
        {
            "id": "review_blockers",
            "ok": not blocker_codes,
            "detail": (
                "no blocker findings"
                if not blocker_codes
                else "blocker findings: " + ", ".join(blocker_codes)
            ),
        }
    )
    return checks


def _run_and_record(
    root: Path,
    config: Config,
    slug: str,
    *,
    kind: str,
    command: tuple[str, ...],
) -> tuple[dict[str, Any], str | None]:
    run = run_command(
        command,
        cwd=root,
        timeout_seconds=config.timeout_seconds,
        max_output_bytes=config.max_output_bytes,
    )
    evidence = build_run_evidence(root, slug, kind=kind, expect="pass", result=run)
    evidence_path, log_path = write_run_evidence(root, slug, evidence, run)
    run_id = str(evidence["run_id"])
    ok = run.result == "pass"
    detail = (
        f"run {run_id}: exit {run.exit_code}, result {run.result}"
        + (f", {run.error}" if run.error else "")
        + f" (evidence {evidence_path.name}, log {log_path.name})"
    )
    return {"id": f"{kind}_run", "ok": ok, "detail": detail}, run_id


def _check_containment(root: Path, slug: str) -> tuple[bool, str]:
    try:
        directory = feature_dir(root, slug)
        for name in FEATURE_FILE_NAMES:
            path = directory / name
            if path.exists() or path.is_symlink():
                resolved = path.resolve(strict=False)
                try:
                    resolved.relative_to(directory.resolve())
                except ValueError:
                    return False, f"{name} escapes the feature directory"
                metadata = path.lstat()
                if metadata.st_nlink > 1:
                    return False, f"{name} has multiple hard links"
        for name in ("evidence", "runs"):
            path = directory / name
            if path.exists():
                if not path.is_dir():
                    return False, f"{name} is not a directory"
                ensure_within(directory, path, label=name)
        for path in directory.rglob("*"):
            if path.is_symlink():
                resolved = path.resolve(strict=False)
                try:
                    resolved.relative_to(directory.resolve())
                except ValueError:
                    return False, f"{path.name} is a symlink that escapes the feature directory"
                continue
            if path.is_file():
                try:
                    if path.lstat().st_nlink > 1:
                        return False, f"{path.name} has multiple hard links"
                except OSError:
                    return False, f"could not inspect {path.name}"
    except (ConfigError, OSError) as exc:
        return False, str(exc)
    return True, "all feature paths are inside the feature directory"


def _scan_feature_secrets(root: Path, slug: str) -> list[str]:
    directory = feature_dir(root, slug)
    findings: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    suffixes = {".md", ".json", ".log", ".txt", ".yaml", ".yml", ".toml"}
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        if path.is_symlink():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        relative = path.relative_to(directory).as_posix()
        for hit in scan_for_secrets(text):
            key = (relative, hit.kind, hit.line)
            if key in seen:
                continue
            seen.add(key)
            findings.append(f"{relative}:{hit.line}: {hit.kind}")
    return findings
