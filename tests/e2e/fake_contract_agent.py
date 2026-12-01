#!/usr/bin/env python3
"""Scripted executor for the contract end-to-end tests.

This is not an AI agent. It makes fixed edits, runs the work order's approved
command for a red run and a green run, and writes red/green evidence. It never
calls a model, the network, or git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TEST_SOURCE = """\
from discount import apply_discount


def test_discount() -> None:
    assert apply_discount(100, 10) == 90
"""

IMPLEMENTATION = """\
def apply_discount(total: int, percent: int) -> int:
    return total - (total * percent // 100)
"""


def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def test_command(work_order: dict[str, Any]) -> tuple[str, list[str]]:
    test_plan = work_order.get("test_plan")
    if not isinstance(test_plan, dict):
        raise SystemExit("work order has no test_plan")
    commands = test_plan.get("commands")
    if not isinstance(commands, list) or not commands:
        raise SystemExit("work order has no commands")
    chosen = commands[0]
    for command in commands:
        if isinstance(command, dict) and command.get("id") == "cmd-test":
            chosen = command
            break
    if not isinstance(chosen, dict) or not isinstance(chosen.get("argv"), list):
        raise SystemExit("work order command has no argv")
    argv = [str(part) for part in chosen["argv"]]
    return str(chosen.get("id") or "cmd-test"), argv


def test_paths(work_order: dict[str, Any]) -> list[str]:
    test_plan = work_order.get("test_plan")
    if not isinstance(test_plan, dict):
        return []
    mapping = test_plan.get("acceptance_map")
    paths: list[str] = []
    if isinstance(mapping, list):
        for entry in mapping:
            if not isinstance(entry, dict):
                continue
            for path in entry.get("test_paths", []) or []:
                paths.append(str(path))
    return sorted(set(paths))


def run(argv: list[str], repo: Path) -> tuple[int, str, str, str]:
    started = now()
    result = subprocess.run(
        argv,
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    finished = now()
    log = (result.stdout + result.stderr)[-4000:]
    return result.returncode, log, started, finished


def run_record(
    *,
    run_id: str,
    command_id: str,
    result: str,
    test_path: str,
    digest: str,
    started: str,
    finished: str,
    log: str,
) -> dict[str, Any]:
    return {
        "id": run_id,
        "command_id": command_id,
        "result": result,
        "started_at": started,
        "finished_at": finished,
        "test_files": {test_path: digest},
        "log": log,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Scripted contract executor")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--work-order", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--skip-red", action="store_true")
    parser.add_argument("--skip-green", action="store_true")
    args = parser.parse_args()
    if args.skip_red and args.skip_green:
        raise SystemExit("nothing to do: both red and green runs skipped")

    repo = Path(args.repo).resolve()
    work_order_path = Path(args.work_order)
    if not work_order_path.is_absolute():
        work_order_path = (repo / work_order_path).resolve()
    work_order = json.loads(work_order_path.read_text(encoding="utf-8"))
    approval = work_order.get("approval")
    if not isinstance(approval, dict) or not isinstance(approval.get("spec_hash"), str):
        raise SystemExit("work order has no approval hash")

    command_id, argv = test_command(work_order)
    paths = test_paths(work_order)
    test_path = paths[0] if paths else "tests/test_discount.py"
    test_file = (repo / test_path).resolve()
    try:
        test_file.relative_to(repo)
    except ValueError as exc:
        raise SystemExit(f"test path escapes the repository: {test_path}") from exc
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(TEST_SOURCE, encoding="utf-8")
    digest = sha256_file(test_file)

    runs: list[dict[str, Any]] = []
    if not args.skip_red:
        code, log, started, finished = run(argv, repo)
        if code == 0:
            raise SystemExit("red run passed unexpectedly")
        runs.append(
            run_record(
                run_id="red-1",
                command_id=command_id,
                result="fail",
                test_path=test_path,
                digest=digest,
                started=started,
                finished=finished,
                log=log,
            )
        )
        time.sleep(0.01)

    if not args.skip_green:
        (repo / "discount.py").write_text(IMPLEMENTATION, encoding="utf-8")
        if sha256_file(test_file) != digest:
            raise SystemExit("test file changed between the red and green runs")
        code, log, started, finished = run(argv, repo)
        if code != 0:
            raise SystemExit(f"green run failed with exit {code}: {log[-500:]}")
        runs.append(
            run_record(
                run_id="green-1",
                command_id=command_id,
                result="pass",
                test_path=test_path,
                digest=digest,
                started=started,
                finished=finished,
                log=log,
            )
        )

    evidence = {
        "schema_version": 1,
        "work_order_id": work_order.get("work_order_id"),
        "spec_hash": approval["spec_hash"],
        "runs": runs,
    }
    evidence_path = Path(args.evidence)
    if not evidence_path.is_absolute():
        evidence_path = (repo / evidence_path).resolve()
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "evidence": str(evidence_path), "runs": len(runs)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
