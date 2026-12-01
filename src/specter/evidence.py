"""Build, hash, and persist run and verification evidence."""

from __future__ import annotations

import json
import secrets as random_secrets
import shlex
from pathlib import Path
from typing import Any

from specter.errors import ConfigError
from specter.paths import (
    ensure_feature_subdir,
    feature_dir,
    feature_file,
    validate_run_id,
)
from specter.redact import redact_argv
from specter.runner import RunResult
from specter.util import (
    atomic_write_text,
    parse_timestamp,
    read_json,
    sha256_bytes,
    write_json,
)

SCHEMA_VERSION = 1
KINDS = ("test", "lint", "verify")
EXPECTATIONS = ("pass", "fail", "any")
ARTIFACT_NAMES = ("brief.md", "design.md", "tasks.json")


def new_run_id(started_at: str) -> str:
    """Create a sortable unique run id from a UTC start timestamp."""

    parsed = parse_timestamp(started_at, field="run start")
    prefix = parsed.strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}-{random_secrets.token_hex(3)}"


def expectation_matches(expect: str, result: str) -> bool:
    if expect not in EXPECTATIONS:
        raise ConfigError(f"unknown expectation: {expect!r}")
    if result not in {"pass", "fail"}:
        raise ConfigError(f"unknown run result: {result!r}")
    if expect == "any":
        return True
    return expect == result


def artifact_hashes(root: Path, slug: str) -> dict[str, str]:
    """Hash the core feature artifacts that a run was based on."""

    hashes: dict[str, str] = {}
    for name in ARTIFACT_NAMES:
        path = feature_file(root, slug, name)
        if path.is_file():
            try:
                hashes[name] = sha256_bytes(path.read_bytes())
            except OSError as exc:
                raise ConfigError(f"could not hash {name}: {exc}") from exc
    return hashes


def build_run_evidence(
    root: Path,
    slug: str,
    *,
    kind: str,
    expect: str,
    result: RunResult,
) -> dict[str, Any]:
    """Build the machine-readable record for one command run."""

    if kind not in KINDS:
        raise ConfigError(f"unknown run kind: {kind!r}")
    command, command_redactions = redact_argv(result.argv)
    matched = expectation_matches(expect, result.result)
    cwd_display = _relative_cwd(result.cwd, root)
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": new_run_id(result.started_at),
        "feature": slug,
        "kind": kind,
        "command": command,
        "cwd": cwd_display,
        "expect": expect,
        "exit_code": result.exit_code,
        "result": result.result,
        "matched_expectation": matched,
        "duration_ms": result.duration_ms,
        "started_at": result.started_at,
        "finished_at": result.finished_at,
        "stdout_sha256": result.stdout_sha256,
        "stderr_sha256": result.stderr_sha256,
        "stdout_bytes": result.stdout_bytes,
        "stderr_bytes": result.stderr_bytes,
        "stdout_stored_bytes": len(result.stdout.encode("utf-8")),
        "stderr_stored_bytes": len(result.stderr.encode("utf-8")),
        "truncated": result.truncated,
        "stdout_truncated": result.stdout_truncated,
        "stderr_truncated": result.stderr_truncated,
        "timed_out": result.timed_out,
        "error": result.error,
        "redactions": result.redactions + command_redactions,
        "decoding_errors": result.decoding_errors,
        "artifacts": artifact_hashes(root, slug),
    }


def write_run_evidence(
    root: Path,
    slug: str,
    evidence: dict[str, Any],
    result: RunResult,
) -> tuple[Path, Path]:
    """Write the run log and evidence record atomically.

    The log is written first; an evidence file never points at a missing log.
    """

    run_id = validate_run_id(str(evidence["run_id"]))
    evidence_dir = ensure_feature_subdir(root, slug, "evidence")
    runs_dir = ensure_feature_subdir(root, slug, "runs")
    evidence_path = evidence_dir / f"{run_id}.json"
    log_path = runs_dir / f"{run_id}.log"
    if evidence_path.exists() or log_path.exists():
        raise ConfigError(f"run id collision: {run_id}")
    log_text = render_run_log(evidence, result)
    atomic_write_text(log_path, log_text)
    write_json(evidence_path, evidence)
    return evidence_path, log_path


def render_run_log(evidence: dict[str, Any], result: RunResult) -> str:
    """Render the human-readable run log (already redacted and truncated)."""

    command = evidence.get("command", [])
    command_text = shlex.join([str(item) for item in command])
    lines = [
        f"run_id: {evidence.get('run_id')}",
        f"feature: {evidence.get('feature')}",
        f"kind: {evidence.get('kind')}",
        f"command: {command_text}",
        f"cwd: {evidence.get('cwd')}",
        f"expect: {evidence.get('expect')}",
        f"result: {evidence.get('result')}",
        f"matched_expectation: {str(evidence.get('matched_expectation')).lower()}",
        f"exit_code: {evidence.get('exit_code')}",
        f"timed_out: {str(evidence.get('timed_out')).lower()}",
        f"started_at: {evidence.get('started_at')}",
        f"finished_at: {evidence.get('finished_at')}",
        f"duration_ms: {evidence.get('duration_ms')}",
        f"stdout_bytes: {evidence.get('stdout_bytes')}",
        f"stderr_bytes: {evidence.get('stderr_bytes')}",
        f"truncated: {str(evidence.get('truncated')).lower()}",
        f"redactions: {evidence.get('redactions')}",
        f"error: {evidence.get('error') or ''}",
        "",
        "--- stdout ---",
        result.stdout,
        "--- stderr ---",
        result.stderr,
    ]
    return "\n".join(lines) + "\n"


def build_verification_evidence(
    root: Path,
    slug: str,
    *,
    checks: list[dict[str, Any]],
    result: str,
    stage_before: str,
    stage_after: str,
    reason: str | None,
    run_ids: list[str],
    started_at: str,
    finished_at: str,
    duration_ms: int,
) -> dict[str, Any]:
    """Build the audit record for a whole verification pass."""

    if result not in {"pass", "fail"}:
        raise ConfigError(f"unknown verification result: {result!r}")
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": new_run_id(started_at),
        "feature": slug,
        "kind": "verify",
        "command": [],
        "cwd": ".",
        "expect": "pass",
        "exit_code": 0 if result == "pass" else 1,
        "result": result,
        "matched_expectation": result == "pass",
        "duration_ms": duration_ms,
        "started_at": started_at,
        "finished_at": finished_at,
        "stdout_sha256": sha256_bytes(b""),
        "stderr_sha256": sha256_bytes(b""),
        "stdout_bytes": 0,
        "stderr_bytes": 0,
        "truncated": False,
        "checks": checks,
        "run_ids": run_ids,
        "stage_before": stage_before,
        "stage_after": stage_after,
        "blocked_reason": reason,
        "artifacts": artifact_hashes(root, slug),
    }


def write_verification_evidence(
    root: Path,
    slug: str,
    evidence: dict[str, Any],
    checks: list[dict[str, Any]],
) -> tuple[Path, Path]:
    """Write a verification evidence record and a readable check log."""

    run_id = validate_run_id(str(evidence["run_id"]))
    evidence_dir = ensure_feature_subdir(root, slug, "evidence")
    runs_dir = ensure_feature_subdir(root, slug, "runs")
    evidence_path = evidence_dir / f"{run_id}.json"
    log_path = runs_dir / f"{run_id}.log"
    if evidence_path.exists() or log_path.exists():
        raise ConfigError(f"run id collision: {run_id}")
    lines = [
        f"run_id: {evidence.get('run_id')}",
        f"feature: {evidence.get('feature')}",
        "kind: verify",
        f"result: {evidence.get('result')}",
        f"stage_before: {evidence.get('stage_before')}",
        f"stage_after: {evidence.get('stage_after')}",
        f"started_at: {evidence.get('started_at')}",
        f"finished_at: {evidence.get('finished_at')}",
        f"duration_ms: {evidence.get('duration_ms')}",
        f"reason: {evidence.get('blocked_reason') or ''}",
        "",
        "--- checks ---",
    ]
    for check in checks:
        status = "PASS" if check.get("ok") else "FAIL"
        detail = str(check.get("detail") or "").replace("\n", " ")
        lines.append(f"{status} {check.get('id')}: {detail}")
    atomic_write_text(log_path, "\n".join(lines) + "\n")
    write_json(evidence_path, evidence)
    return evidence_path, log_path


def read_evidence(root: Path, slug: str) -> list[dict[str, Any]]:
    """Read all evidence records for a feature, oldest first by finish time."""

    evidence_dir = feature_dir(root, slug) / "evidence"
    if not evidence_dir.exists():
        return []
    if not evidence_dir.is_dir():
        raise ConfigError(f"evidence path is not a directory: {evidence_dir}")
    records: list[dict[str, Any]] = []
    for path in sorted(evidence_dir.glob("*.json")):
        if path.name.startswith("."):
            continue
        if path.is_symlink():
            raise ConfigError(f"evidence file must not be a symlink: {path}")
        try:
            resolved = path.resolve(strict=False)
            resolved.relative_to(evidence_dir.resolve())
        except ValueError as exc:
            raise ConfigError(f"evidence file escapes the feature directory: {path}") from exc
        record = read_json(path, label=f"{slug}/evidence/{path.name}")
        records.append(_validate_record(record, path, slug))
    records.sort(
        key=lambda record: (
            parse_timestamp(str(record["finished_at"]), field="evidence finished_at"),
            str(record["run_id"]),
        )
    )
    return records


def latest_run(root: Path, slug: str, *, kind: str | None = None) -> dict[str, Any] | None:
    records = read_evidence(root, slug)
    if kind is not None:
        records = [record for record in records if record.get("kind") == kind]
    if not records:
        return None
    return records[-1]


def latest_passing_test_finished_at(root: Path, slug: str) -> str | None:
    records = read_evidence(root, slug)
    candidates = [
        record
        for record in records
        if record.get("kind") == "test" and record.get("result") == "pass"
    ]
    if not candidates:
        return None
    return str(candidates[-1]["finished_at"])


def summarize_run(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None:
        return None
    return {
        "run_id": record.get("run_id"),
        "kind": record.get("kind"),
        "result": record.get("result"),
        "exit_code": record.get("exit_code"),
        "timed_out": record.get("timed_out", False),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "duration_ms": record.get("duration_ms"),
    }


def _validate_record(record: Any, path: Path, slug: str) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ConfigError(f"corrupt evidence record (not an object): {path}")
    for key in ("run_id", "feature", "kind", "result", "started_at", "finished_at"):
        if key not in record:
            raise ConfigError(f"corrupt evidence record missing {key}: {path}")
    try:
        validate_run_id(str(record["run_id"]))
    except ConfigError as exc:
        raise ConfigError(f"corrupt evidence record: {exc}") from exc
    if record.get("feature") != slug:
        raise ConfigError(f"corrupt evidence record has the wrong feature: {path}")
    if record["kind"] not in KINDS:
        raise ConfigError(f"corrupt evidence record has unknown kind: {path}")
    if record["result"] not in {"pass", "fail"}:
        raise ConfigError(f"corrupt evidence record has unknown result: {path}")
    parse_timestamp(str(record["started_at"]), field="evidence started_at")
    parse_timestamp(str(record["finished_at"]), field="evidence finished_at")
    return record


def _relative_cwd(cwd: Path, root: Path) -> str:
    try:
        relative = cwd.resolve().relative_to(Path(root).resolve())
    except ValueError as exc:
        raise ConfigError(f"run cwd escapes the project root: {cwd}") from exc
    text = relative.as_posix()
    return text if text else "."


def render_checks_json(checks: list[dict[str, Any]]) -> str:
    """Stable JSON rendering for callers that want a compact check summary."""

    return json.dumps(checks, indent=2, ensure_ascii=False)
