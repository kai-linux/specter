"""Headless post-run verification gate for an approved work order.

The gate is deliberately conservative: it validates the contract, verifies the
approved spec hash, runs every approved command fresh, checks red/green
evidence and test-file hashes, scans artifacts and logs for secrets, and writes
a machine-readable ``verification.json``. It never edits the repository.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from specter.audit import record_event
from specter.errors import CheckFailed, ConfigError
from specter.redact import find_secrets
from specter.runner import run_command
from specter.util import parse_timestamp, sha256_bytes, utc_now, write_json
from specter.work_order import (
    artifact_paths,
    load_work_order,
    validate_work_order,
    verify_security_privacy_hash,
    verify_work_order_hash,
)

MAX_OUTPUT_BYTES = 200_000
DEFAULT_TIMEOUT_SECONDS = 600
RUN_RESULTS = ("pass", "fail")


def verify_work_order(
    work_order_path: Path,
    repo: Path,
    *,
    evidence_path: Path | None = None,
    evidence_out: Path | None = None,
) -> dict[str, Any]:
    """Run the gate and return a machine-readable result."""

    repo = repo.expanduser().resolve()
    if not repo.is_dir():
        raise ConfigError(f"repository is not a directory: {repo}")
    path = work_order_path.expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    if not path.is_file():
        raise ConfigError(f"work order not found: {path}")
    try:
        relative_order = path.relative_to(repo)
    except ValueError as exc:
        raise ConfigError(f"work order must live inside the repository: {path}") from exc

    checks: list[dict[str, Any]] = []
    commands: list[dict[str, Any]] = []
    data: dict[str, Any]
    try:
        data = load_work_order(path)
    except ConfigError as exc:
        raise ConfigError(str(exc)) from exc

    findings = validate_work_order(data, path=path)
    checks.append(
        {
            "id": "work_order_valid",
            "ok": not findings,
            "detail": (
                "structural validation passed"
                if not findings
                else f"{len(findings)} finding(s); first: "
                f"{findings[0]['code']} at {findings[0]['path']}"
            ),
        }
    )
    if findings:
        return _finish(
            data=None,
            repo=repo,
            path=path,
            relative_order=relative_order,
            checks=checks,
            commands=commands,
            evidence=None,
            evidence_out=evidence_out,
        )

    try:
        verify_work_order_hash(data, repo)
    except CheckFailed as exc:
        checks.append({"id": "spec_hash", "ok": False, "detail": str(exc)})
        return _finish(
            data=data,
            repo=repo,
            path=path,
            relative_order=relative_order,
            checks=checks,
            commands=commands,
            evidence=None,
            evidence_out=evidence_out,
        )
    checks.append({"id": "spec_hash", "ok": True, "detail": "approval hash matches the artifacts"})

    try:
        verify_security_privacy_hash(data)
    except CheckFailed as exc:
        checks.append({"id": "security_privacy_hash", "ok": False, "detail": str(exc)})
        return _finish(
            data=data,
            repo=repo,
            path=path,
            relative_order=relative_order,
            checks=checks,
            commands=commands,
            evidence=None,
            evidence_out=evidence_out,
        )
    checks.append(
        {
            "id": "security_privacy_hash",
            "ok": True,
            "detail": "security/privacy hash matches the approved obligations",
        }
    )

    evidence = _load_evidence(evidence_path)
    raw_plan = data.get("test_plan")
    test_plan: dict[str, Any] = raw_plan if isinstance(raw_plan, dict) else {}
    raw_commands = test_plan.get("commands")
    plan_commands = raw_commands if isinstance(raw_commands, list) else []

    for command in plan_commands:
        checks.append(_run_command_check(command, repo, commands))

    test_paths = _test_paths(test_plan)
    _check_red_green(data, evidence, checks, test_paths)
    _check_test_integrity(repo, evidence, test_paths, checks)
    _check_secrets(data, repo, commands, evidence, checks)

    return _finish(
        data=data,
        repo=repo,
        path=path,
        relative_order=relative_order,
        checks=checks,
        commands=commands,
        evidence=evidence,
        evidence_out=evidence_out,
    )


def _run_command_check(command: Any, repo: Path, records: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(command, dict):
        return {"id": "command_invalid", "ok": False, "detail": "command entry is not an object"}
    command_id = str(command.get("id") or "")
    argv = command.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(part, str) for part in argv):
        return {
            "id": f"command_{command_id or 'unknown'}",
            "ok": False,
            "detail": "argv must be a non-empty list of strings",
        }
    cwd = _resolve_cwd(repo, command.get("cwd"))
    if cwd is None or not cwd.is_dir():
        return {
            "id": f"command_{command_id}",
            "ok": False,
            "detail": f"cwd escapes the repository: {command.get('cwd')!r}",
        }
    timeout = command.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if not isinstance(timeout, int) or not 1 <= timeout <= 86400:
        return {
            "id": f"command_{command_id}",
            "ok": False,
            "detail": "timeout_seconds must be an integer between 1 and 86400",
        }
    result = run_command(
        tuple(argv), cwd=cwd, timeout_seconds=timeout, max_output_bytes=MAX_OUTPUT_BYTES
    )
    expected = str(command.get("expect") or "pass")
    observed = "pass" if result.passed and not result.timed_out else "fail"
    records.append(
        {
            "id": command_id,
            "argv": list(argv),
            "cwd": _relative(cwd, repo),
            "exit_code": result.exit_code,
            "result": observed,
            "expected": expected,
            "duration_ms": result.duration_ms,
            "timed_out": result.timed_out,
            "stdout_sha256": result.stdout_sha256,
            "stderr_sha256": result.stderr_sha256,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    )
    ok = observed == expected and not result.timed_out
    detail = f"exit {result.exit_code} in {result.duration_ms} ms"
    if result.timed_out:
        detail = f"timed out after {timeout}s"
    return {"id": f"command_{command_id}", "ok": ok, "detail": detail}


def _load_evidence(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    source = path.expanduser()
    if not source.is_absolute():
        source = Path.cwd() / source
    if not source.is_file():
        raise ConfigError(f"evidence file not found: {source}")
    try:
        value = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"evidence is not valid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ConfigError("evidence must be a JSON object")
    runs = value.get("runs")
    if not isinstance(runs, list):
        raise ConfigError("evidence.runs must be an array")
    for index, run in enumerate(runs):
        if not isinstance(run, dict):
            raise ConfigError(f"evidence.runs[{index}] must be an object")
        if run.get("result") not in RUN_RESULTS:
            raise ConfigError(f"evidence.runs[{index}].result must be pass or fail")
        for field in ("id", "command_id"):
            if not isinstance(run.get(field), str) or not run.get(field):
                raise ConfigError(f"evidence.runs[{index}].{field} must be a non-empty string")
        for field in ("started_at", "finished_at"):
            parse_timestamp(str(run.get(field) or ""), field=f"evidence.runs[{index}].{field}")
        test_files = run.get("test_files")
        if test_files is not None and not isinstance(test_files, dict):
            raise ConfigError(f"evidence.runs[{index}].test_files must be an object")
    return value


def _check_red_green(
    data: dict[str, Any],
    evidence: dict[str, Any] | None,
    checks: list[dict[str, Any]],
    test_paths: set[str],
) -> None:
    raw_plan = data.get("test_plan")
    test_plan: dict[str, Any] = raw_plan if isinstance(raw_plan, dict) else {}
    required = bool(test_plan.get("red_green_required"))
    if not required:
        checks.append({"id": "red_green", "ok": True, "detail": "not required by the test plan"})
        return
    if evidence is None:
        checks.append(
            {"id": "red_green", "ok": False, "detail": "red/green evidence file is required"}
        )
        return
    if str(evidence.get("work_order_id")) != str(data.get("work_order_id")):
        checks.append(
            {"id": "red_green", "ok": False, "detail": "evidence work_order_id does not match"}
        )
        return
    raw_approval = data.get("approval")
    approval: dict[str, Any] = raw_approval if isinstance(raw_approval, dict) else {}
    if str(evidence.get("spec_hash")) != str(approval.get("spec_hash")):
        checks.append(
            {"id": "red_green", "ok": False, "detail": "evidence spec_hash does not match"}
        )
        return

    runs = [run for run in evidence.get("runs", []) if isinstance(run, dict)]
    command_ids = _tdd_commands(test_plan, test_paths)
    for command_id in sorted(command_ids):
        reds = [
            run
            for run in runs
            if run.get("command_id") == command_id and run.get("result") == "fail"
        ]
        greens = [
            run
            for run in runs
            if run.get("command_id") == command_id and run.get("result") == "pass"
        ]
        if not reds:
            checks.append(
                {
                    "id": "red_green",
                    "ok": False,
                    "detail": f"no failing (red) run for {command_id}",
                }
            )
            continue
        if not greens:
            checks.append(
                {
                    "id": "red_green",
                    "ok": False,
                    "detail": f"no passing (green) run for {command_id}",
                }
            )
            continue
        ordered = False
        for red in reds:
            for green in greens:
                try:
                    ordered = ordered or parse_timestamp(
                        str(red.get("finished_at") or "")
                    ) <= parse_timestamp(str(green.get("started_at") or ""))
                except ConfigError:  # validated on load; treat as not ordered
                    ordered = False
        if not ordered:
            checks.append(
                {
                    "id": "red_green",
                    "ok": False,
                    "detail": f"red run for {command_id} is not before the green run",
                }
            )
            continue
        checks.append(
            {"id": "red_green", "ok": True, "detail": f"red -> green evidence for {command_id}"}
        )


def _check_test_integrity(
    repo: Path,
    evidence: dict[str, Any] | None,
    test_paths: set[str],
    checks: list[dict[str, Any]],
) -> None:
    if not test_paths:
        checks.append({"id": "test_integrity", "ok": True, "detail": "no test paths declared"})
        return
    runs = [run for run in (evidence.get("runs", []) if evidence else []) if isinstance(run, dict)]
    greens = [run for run in runs if run.get("result") == "pass"]
    reds = [run for run in runs if run.get("result") == "fail"]
    for relative in sorted(test_paths):
        target = _resolve_path(repo, relative)
        if target is None or not target.is_file():
            checks.append(
                {"id": "test_integrity", "ok": False, "detail": f"test file is missing: {relative}"}
            )
            continue
        current = f"sha256:{sha256_bytes(target.read_bytes())}"
        green_hashes = [run.get("test_files", {}).get(relative) for run in greens]
        green_hashes = [value for value in green_hashes if isinstance(value, str)]
        if not green_hashes:
            checks.append(
                {
                    "id": "test_integrity",
                    "ok": False,
                    "detail": f"no green evidence hash for {relative}",
                }
            )
            continue
        if any(value != current for value in green_hashes):
            checks.append(
                {
                    "id": "test_integrity",
                    "ok": False,
                    "detail": f"test file changed after the green run: {relative}",
                }
            )
            continue
        red_hashes = [run.get("test_files", {}).get(relative) for run in reds]
        red_hashes = [value for value in red_hashes if isinstance(value, str)]
        if any(value != current for value in red_hashes):
            checks.append(
                {
                    "id": "test_integrity",
                    "ok": False,
                    "detail": f"test file changed between red and green: {relative}",
                }
            )
            continue
        checks.append(
            {"id": "test_integrity", "ok": True, "detail": f"test file unchanged: {relative}"}
        )


def _check_secrets(
    data: dict[str, Any],
    repo: Path,
    commands: list[dict[str, Any]],
    evidence: dict[str, Any] | None,
    checks: list[dict[str, Any]],
) -> None:
    hits: list[str] = []
    try:
        artifacts = artifact_paths(data, repo)
    except ConfigError:
        artifacts = {}
    for name, path in sorted(artifacts.items()):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for hit in find_secrets(text):
            hits.append(f"artifact {name} ({hit.kind})")
    for record in commands:
        for field in ("stdout", "stderr"):
            for hit in find_secrets(str(record.get(field) or "")):
                hits.append(f"command {record['id']} output ({hit.kind})")
    for run in evidence.get("runs", []) if evidence else []:
        if isinstance(run, dict):
            for hit in find_secrets(str(run.get("log") or "")):
                hits.append(f"evidence {run.get('id')} log ({hit.kind})")
    if hits:
        checks.append(
            {
                "id": "secrets",
                "ok": False,
                "detail": "secret-like content found: " + "; ".join(sorted(set(hits))),
            }
        )
    else:
        checks.append({"id": "secrets", "ok": True, "detail": "no secret patterns found"})


def _tdd_commands(test_plan: dict[str, Any], test_paths: set[str]) -> set[str]:
    result: set[str] = set()
    acceptance_map = test_plan.get("acceptance_map")
    if isinstance(acceptance_map, list):
        for entry in acceptance_map:
            if not isinstance(entry, dict):
                continue
            if entry.get("test_paths"):
                for command in entry.get("commands", []):
                    result.add(str(command))
    raw_commands = test_plan.get("commands")
    command_entries = raw_commands if isinstance(raw_commands, list) else []
    ids = [str(command.get("id")) for command in command_entries if isinstance(command, dict)]
    if not result and "cmd-test" in ids:
        result.add("cmd-test")
    if not result:
        result.update(ids[:1])
    return result


def _test_paths(test_plan: dict[str, Any]) -> set[str]:
    paths: set[str] = set()
    acceptance_map = test_plan.get("acceptance_map")
    if isinstance(acceptance_map, list):
        for entry in acceptance_map:
            if not isinstance(entry, dict):
                continue
            for path in entry.get("test_paths", []) or []:
                paths.add(str(path))
    return paths


def _resolve_cwd(repo: Path, raw: Any) -> Path | None:
    if raw is None:
        return repo
    if not isinstance(raw, str) or not raw.strip():
        return None
    return _resolve_path(repo, raw)


def _resolve_path(repo: Path, raw: str) -> Path | None:
    candidate = (repo / raw).resolve()
    try:
        candidate.relative_to(repo)
    except ValueError:
        return None
    return candidate


def _relative(path: Path, repo: Path) -> str:
    try:
        return path.relative_to(repo).as_posix()
    except ValueError:
        return str(path)


def _evidence_summary(evidence: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return evidence metadata without raw logs, which may contain secrets."""

    if evidence is None:
        return None
    runs = []
    for run in evidence.get("runs", []):
        if not isinstance(run, dict):
            continue
        runs.append(
            {
                "id": run.get("id"),
                "command_id": run.get("command_id"),
                "result": run.get("result"),
                "started_at": run.get("started_at"),
                "finished_at": run.get("finished_at"),
                "test_files": run.get("test_files", {}),
            }
        )
    return {
        "schema_version": evidence.get("schema_version"),
        "work_order_id": evidence.get("work_order_id"),
        "spec_hash": evidence.get("spec_hash"),
        "runs": runs,
    }


def _finish(
    *,
    data: dict[str, Any] | None,
    repo: Path,
    path: Path,
    relative_order: Path,
    checks: list[dict[str, Any]],
    commands: list[dict[str, Any]],
    evidence: dict[str, Any] | None,
    evidence_out: Path | None,
) -> dict[str, Any]:
    ok = all(check["ok"] for check in checks)
    result: dict[str, Any] = {
        "schema_version": 1,
        "gate": "pass" if ok else "fail",
        "ok": ok,
        "verified_at": utc_now(),
        "repo": str(repo),
        "work_order_path": relative_order.as_posix(),
        "work_order_id": data.get("work_order_id") if data else None,
        "spec_hash": (
            data["approval"]["spec_hash"]
            if data and isinstance(data.get("approval"), dict)
            else None
        ),
        "checks": checks,
        "commands": commands,
        "evidence": _evidence_summary(evidence),
    }
    if evidence_out is not None:
        target = evidence_out.expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
        target.parent.mkdir(parents=True, exist_ok=True)
        write_json(target, result)
        result["evidence_out"] = str(target)
    record_event(
        repo,
        "work_order.verification",
        {
            "work_order_id": result["work_order_id"],
            "spec_hash": result["spec_hash"],
            "gate": result["gate"],
            "failed_checks": [check["id"] for check in checks if not check["ok"]],
        },
    )
    return result
