"""Command line interface for specter.

Parsing and presentation live here; filesystem and state rules live in the
domain modules. Every command returns an exit code, and every failure maps to a
typed error with a stable code.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

from specter import __version__
from specter.audit import ledger_file
from specter.brief import brief_issues
from specter.compile import compile_feature
from specter.config import load_config
from specter.contract import contract_root, grill_session_dir
from specter.design import design_issues
from specter.doctor import diagnose, doctor_root, has_errors
from specter.errors import (
    CheckFailed,
    ConfigError,
    SpecterError,
    StateError,
    UsageError,
)
from specter.evidence import (
    build_run_evidence,
    latest_passing_test_finished_at,
    write_run_evidence,
)
from specter.features import (
    feature_status,
    init_project,
    list_statuses,
    maybe_mark_built,
    new_feature,
)
from specter.grill import (
    check_session,
    finalize_session,
    load_session,
    next_question,
    question_payload,
    record_answer,
    record_review,
    start_session,
)
from specter.grill import (
    progress as grill_progress,
)
from specter.handoff import run_handoff
from specter.ledger import verify_ledger
from specter.paths import (
    display_path,
    ensure_within,
    feature_file,
    find_project_root,
    migrate_local_state,
    reject_symlink,
)
from specter.plugin_install import install_plugin, install_target
from specter.runner import run_command
from specter.state import approve, block, load_state, save_state, transition, unblock
from specter.tasks import (
    all_done,
    change_status,
    find_task,
    load_tasks,
    read_tasks_data,
    save_tasks,
    start_first_eligible,
    tasks_issues,
)
from specter.util import require_actor, utc_now
from specter.verify import run_verification
from specter.verify_order import verify_work_order as run_work_order_gate
from specter.work_order import load_work_order, validate_work_order

PROG = "specter"


class _Parser(argparse.ArgumentParser):
    """Argparse parser that raises a typed error instead of exiting."""

    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog=PROG,
        description="Move a feature from a written brief to verified code.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="print the version and exit",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    init_parser = subparsers.add_parser(
        "init", help="create .specter/local/ in the current project"
    )
    init_parser.add_argument("--name", help="project name (default: directory name)")
    _add_json(init_parser)
    init_parser.set_defaults(handler=_cmd_init)

    migrate_parser = subparsers.add_parser(
        "migrate", help="move legacy .delivery/ state to .specter/local/"
    )
    _add_json(migrate_parser)
    migrate_parser.set_defaults(handler=_cmd_migrate)

    new_parser = subparsers.add_parser("new", help="create a new feature")
    new_parser.add_argument("slug", help="lowercase feature slug")
    new_parser.add_argument("--title", required=True, help="short human title")
    _add_json(new_parser)
    new_parser.set_defaults(handler=_cmd_new)

    status_parser = subparsers.add_parser("status", help="show feature status")
    status_parser.add_argument("slug", nargs="?", help="feature slug (default: all)")
    _add_json(status_parser)
    status_parser.set_defaults(handler=_cmd_status)

    check_parser = subparsers.add_parser("check", help="validate an artifact")
    check_subparsers = check_parser.add_subparsers(
        dest="check_command", required=True, metavar="{brief,design,plan}"
    )
    for name, help_text in (
        ("brief", "validate brief.md and advance draft -> specified"),
        ("design", "validate design.md without changing the stage"),
        ("plan", "validate design.md and tasks.json; advance specified -> planned"),
    ):
        leaf = check_subparsers.add_parser(name, help=help_text)
        leaf.add_argument("slug")
        _add_json(leaf)
        leaf.set_defaults(handler=_cmd_check, artifact=name)

    approve_parser = subparsers.add_parser("approve", help="record a human gate approval")
    approve_parser.add_argument("slug")
    approve_parser.add_argument("--gate", required=True, choices=("design", "build"))
    approve_parser.add_argument("--by", required=True, help="human approver name")
    _add_json(approve_parser)
    approve_parser.set_defaults(handler=_cmd_approve)

    build_parser = subparsers.add_parser("build", help="build-stage commands")
    build_subparsers = build_parser.add_subparsers(
        dest="build_command", required=True, metavar="start"
    )
    start_parser = build_subparsers.add_parser(
        "start", help="enter building and start the first eligible task"
    )
    start_parser.add_argument("slug")
    start_parser.add_argument("--by", required=True, help="human starting the build")
    _add_json(start_parser)
    start_parser.set_defaults(handler=_cmd_build_start)

    task_parser = subparsers.add_parser("task", help="task status commands")
    task_subparsers = task_parser.add_subparsers(dest="task_command", required=True, metavar="set")
    set_parser = task_subparsers.add_parser("set", help="change a task status")
    set_parser.add_argument("slug")
    set_parser.add_argument("task_id")
    set_parser.add_argument(
        "--status", required=True, choices=("todo", "in_progress", "done", "blocked")
    )
    set_parser.add_argument("--reason", help="reason when blocking a task")
    _add_json(set_parser)
    set_parser.set_defaults(handler=_cmd_task_set)

    run_parser = subparsers.add_parser(
        "run",
        help="run a command and record evidence (use '-- CMD...')",
        description=(
            "Run an argv list in the project root, record evidence, and check the "
            "result against --expect. Use '--' before the command."
        ),
    )
    run_parser.add_argument("slug")
    run_parser.add_argument("--kind", required=True, choices=("test", "lint", "verify"))
    run_parser.add_argument("--expect", required=True, choices=("pass", "fail", "any"))
    run_parser.add_argument("--cwd", help="working directory inside the project root")
    _add_json(run_parser)
    run_parser.set_defaults(handler=_cmd_run)

    install_parser = subparsers.add_parser(
        "install-plugin",
        help="install the bundled Opencode skills, agents, and templates into .opencode/",
    )
    install_parser.add_argument(
        "--target",
        help="project root to install into (default: current directory)",
    )
    install_parser.add_argument(
        "--force",
        action="store_true",
        help="replace conflicting files instead of refusing",
    )
    _add_json(install_parser)
    install_parser.set_defaults(handler=_cmd_install_plugin)

    work_order_parser = subparsers.add_parser(
        "work-order", help="validate approved work-order contracts"
    )
    work_order_subparsers = work_order_parser.add_subparsers(
        dest="work_order_command", required=True, metavar="validate"
    )
    work_order_validate = work_order_subparsers.add_parser(
        "validate", help="validate a work-order JSON document"
    )
    work_order_validate.add_argument("--path", required=True, help="work-order JSON file")
    _add_json(work_order_validate)
    work_order_validate.set_defaults(handler=_cmd_work_order_validate)

    compile_parser = subparsers.add_parser(
        "compile", help="compile an approved feature into a work order"
    )
    compile_parser.add_argument("--feature", required=True, help="local feature slug")
    compile_parser.add_argument("--owner", required=True, help="intent owner name")
    compile_parser.add_argument("--repository", required=True, help="repository URL or path")
    compile_parser.add_argument("--base-branch", default="main", help="base branch")
    compile_parser.add_argument("--tracker", required=True, choices=("jira", "github", "file"))
    compile_parser.add_argument("--approved-by", help="approver name override")
    compile_parser.add_argument("--project-key", help="tracker project key")
    compile_parser.add_argument("--issue-type", default="Task", help="tracker issue type")
    compile_parser.add_argument("--label", action="append", help="tracker label (repeatable)")
    compile_parser.add_argument(
        "--component", action="append", help="tracker component (repeatable)"
    )
    compile_parser.add_argument(
        "--code-host", choices=("bitbucket", "github", "local"), help="override provider inference"
    )
    compile_parser.add_argument(
        "--branch-pattern", help="branch pattern, e.g. feature/{work_order_id}"
    )
    compile_parser.add_argument("--pr-target", help="pull-request target branch")
    compile_parser.add_argument("--confluence-space", help="Confluence space key")
    compile_parser.add_argument("--page-title", help="Confluence page title")
    compile_parser.add_argument("--out", help="order directory under .specter/orders/")
    compile_parser.add_argument("--force", action="store_true", help="rewrite an existing order")
    _add_json(compile_parser)
    compile_parser.set_defaults(handler=_cmd_compile)

    grill_parser = subparsers.add_parser("grill", help="run a requirements grill session")
    grill_subparsers = grill_parser.add_subparsers(
        dest="grill_command", required=True, metavar="{start,next,record,review,check,finalize}"
    )
    grill_start = grill_subparsers.add_parser("start", help="start a grill session")
    grill_start.add_argument("--intent", required=True, help="the intent in the owner's words")
    grill_start.add_argument("--owner", required=True, help="intent owner name")
    grill_start.add_argument("--source-ref", help="optional ticket or reference")
    _add_json(grill_start)
    grill_start.set_defaults(handler=_cmd_grill_start)

    grill_next = grill_subparsers.add_parser("next", help="show the next required question")
    grill_next.add_argument("--session", required=True)
    _add_json(grill_next)
    grill_next.set_defaults(handler=_cmd_grill_next)

    grill_record = grill_subparsers.add_parser("record", help="record an answer")
    grill_record.add_argument("--session", required=True)
    grill_record.add_argument("--question", required=True)
    grill_record.add_argument("--answer", action="append", required=True)
    grill_record.add_argument(
        "--open",
        action="store_true",
        help="mark the question open instead of answering it",
    )
    _add_json(grill_record)
    grill_record.set_defaults(handler=_cmd_grill_record)

    grill_review = grill_subparsers.add_parser(
        "review", help="record the adversarial review result"
    )
    grill_review.add_argument("--session", required=True)
    grill_review.add_argument("--reviewer", default="specter-grill-reviewer", help="reviewer name")
    grill_review.add_argument("--overall", required=True, choices=("PASS", "FAIL", "INCONCLUSIVE"))
    grill_review.add_argument(
        "--findings-file",
        help="JSON file containing the reviewer's findings array",
    )
    grill_review.add_argument("--accepted-by", help="owner accepting a non-PASS review")
    grill_review.add_argument("--accepted-reason", help="why the unresolved finding is accepted")
    _add_json(grill_review)
    grill_review.set_defaults(handler=_cmd_grill_review)

    grill_check = grill_subparsers.add_parser("check", help="validate session completeness")
    grill_check.add_argument("--session", required=True)
    _add_json(grill_check)
    grill_check.set_defaults(handler=_cmd_grill_check)

    grill_finalize = grill_subparsers.add_parser("finalize", help="write the approved work order")
    grill_finalize.add_argument("--session", required=True)
    grill_finalize.add_argument("--by", required=True, help="approving owner name")
    grill_finalize.add_argument(
        "--confirm-hash", required=True, help="the exact approved spec hash"
    )
    grill_finalize.add_argument(
        "--confirm-security-hash",
        required=True,
        help="the exact approved security/privacy hash",
    )
    _add_json(grill_finalize)
    grill_finalize.set_defaults(handler=_cmd_grill_finalize)

    handoff_parser = subparsers.add_parser(
        "handoff", help="create or dry-run a tracker handoff for an order"
    )
    handoff_parser.add_argument("--work-order", required=True, help="path to work-order.json")
    handoff_parser.add_argument("--repo", default=".", help="repository root containing the order")
    handoff_parser.add_argument("--tracker", choices=("jira", "github", "file"))
    handoff_parser.add_argument("--out", help="directory for handoff.json and issue.md")
    handoff_parser.add_argument("--comment", help="comment to add after creating the item")
    handoff_parser.add_argument(
        "--confluence", action="store_true", help="also publish the spec page (dry-run aware)"
    )
    handoff_parser.add_argument(
        "--execute",
        action="store_true",
        help="perform network/CLI writes; without it the handoff is a dry run",
    )
    _add_json(handoff_parser)
    handoff_parser.set_defaults(handler=_cmd_handoff)

    verify_parser = subparsers.add_parser("verify", help="run all verification checks")
    verify_parser.add_argument("slug")
    _add_json(verify_parser)
    verify_parser.set_defaults(handler=_cmd_verify)

    ledger_parser = subparsers.add_parser("ledger", help="inspect the audit ledger")
    ledger_subparsers = ledger_parser.add_subparsers(
        dest="ledger_command", required=True, metavar="verify"
    )
    ledger_verify = ledger_subparsers.add_parser("verify", help="verify the hash chain")
    ledger_verify.add_argument("--path", help="ledger file (default: .specter/ledger.jsonl)")
    _add_json(ledger_verify)
    ledger_verify.set_defaults(handler=_cmd_ledger_verify)

    verify_order_parser = subparsers.add_parser(
        "verify-work-order", help="run the headless post-run verification gate"
    )
    verify_order_parser.add_argument("--work-order", required=True, help="path to work-order.json")
    verify_order_parser.add_argument("--repo", default=".", help="repository root")
    verify_order_parser.add_argument("--evidence", help="red/green evidence JSON")
    verify_order_parser.add_argument(
        "--evidence-out", required=True, help="write verification.json here"
    )
    _add_json(verify_order_parser)
    verify_order_parser.set_defaults(handler=_cmd_verify_work_order)

    doctor_parser = subparsers.add_parser("doctor", help="diagnose project state")
    _add_json(doctor_parser)
    doctor_parser.set_defaults(handler=_cmd_doctor)

    block_parser = subparsers.add_parser("block", help="block a feature with a reason")
    block_parser.add_argument("slug")
    block_parser.add_argument("--reason", required=True)
    block_parser.add_argument("--by", help="person blocking the feature")
    _add_json(block_parser)
    block_parser.set_defaults(handler=_cmd_block)

    unblock_parser = subparsers.add_parser("unblock", help="resume a blocked feature with a reason")
    unblock_parser.add_argument("slug")
    unblock_parser.add_argument("--reason", required=True)
    unblock_parser.add_argument("--by", help="person resuming the feature")
    _add_json(unblock_parser)
    unblock_parser.set_defaults(handler=_cmd_unblock)

    return parser


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a stable JSON object instead of prose",
    )


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    cli_args, command_args, had_separator = _split_command_separator(raw)
    json_mode = "--json" in cli_args
    parser = build_parser()
    try:
        args = parser.parse_args(cli_args)
        if args.command != "run" and (command_args or had_separator):
            raise UsageError("only the 'run' command accepts arguments after '--'")
        if args.command == "run" and not command_args:
            raise UsageError(
                "run requires a command after '--'",
                hint="specter run SLUG --kind test --expect pass -- pytest -q",
            )
        handler = args.handler
        return int(handler(args, command_args))
    except SpecterError as exc:
        _print_error(exc, json_mode=json_mode)
        return exc.exit_code
    except OSError as exc:
        _print_error(
            ConfigError(f"filesystem error: {exc}"),
            json_mode=json_mode,
        )
        return 2
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - last-resort boundary
        if os.environ.get("SPECTER_DEBUG") or os.environ.get("DELIVER_DEBUG"):
            traceback.print_exc()
        print(f"error: internal error: {exc}", file=sys.stderr)
        return 3


def _split_command_separator(argv: list[str]) -> tuple[list[str], list[str], bool]:
    if "--" not in argv:
        return argv, [], False
    index = argv.index("--")
    return argv[:index], argv[index + 1 :], True


def _print_error(error: SpecterError, *, json_mode: bool) -> None:
    if json_mode:
        payload = {
            "ok": False,
            "error": {
                "code": error.code,
                "message": error.message,
                "hint": error.hint,
            },
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    print(f"error: {error.message}", file=sys.stderr)
    if error.hint:
        print(f"hint: {error.hint}", file=sys.stderr)


def _emit(data: dict[str, Any], *, json_mode: bool, human: list[str] | None = None) -> None:
    if json_mode:
        payload = {"ok": True, **data}
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    if human:
        print("\n".join(human))


def _cmd_init(args: argparse.Namespace, _command_args: list[str]) -> int:
    result = init_project(Path.cwd(), args.name)
    created = "created" if result["config_created"] else "kept existing"
    human = [
        f"Initialized specter project {result['project']!r} at {result['root']}",
        f"  config: .specter/local/config.json ({created})",
        f"  rules:  .specter/local/rules.md "
        f"({'created' if result['rules_created'] else 'kept existing'})",
    ]
    if result["migrated"]:
        human.append("  migrated legacy .delivery/ to .specter/local/")
    human.extend(["", 'Next: specter new <slug> --title "Short title"'])
    _emit(
        {
            "project": result["project"],
            "root": str(result["root"]),
            "state_dir": result["state_dir"],
            "config_created": result["config_created"],
            "rules_created": result["rules_created"],
            "migrated": result["migrated"],
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_migrate(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    result = migrate_local_state(root)
    if result["migrated"]:
        human = [f"Migrated {result['source']}/ to {result['target']}/ in {root}"]
    else:
        human = [
            f"Nothing to migrate: no {result['source']}/ directory in {root} "
            f"(state is already in {result['target']}/)"
        ]
    _emit(
        {
            "root": str(root),
            "migrated": result["migrated"],
            "from": result["source"],
            "to": result["target"],
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_new(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    result = new_feature(root, args.slug, args.title)
    next_step = result["next"]
    human = [
        f"Created feature {result['feature']!r} ({result['stage']})",
        f"  title:   {result['title']}",
        f"  folder:  {result['directory']}",
        "",
        f"Next: {next_step['summary']}",
    ]
    if next_step["command"]:
        human.append(f"      {next_step['command']}")
    _emit(
        {
            "feature": result["feature"],
            "title": result["title"],
            "stage": result["stage"],
            "directory": result["directory"],
            "next": next_step,
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_status(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    config = load_config(root)
    if args.slug:
        status = feature_status(root, config, args.slug)
        _emit(status, json_mode=args.json, human=_format_status(status))
        return 0
    statuses = list_statuses(root, config)
    human: list[str] = []
    if not statuses:
        human.append("No features yet.")
        human.append('Create one with: specter new <slug> --title "Short title"')
    else:
        human.append(f"Features: {len(statuses)}")
        for status in statuses:
            human.append("")
            human.extend(_format_status(status, compact=True))
    _emit(
        {"features": statuses},
        json_mode=args.json,
        human=human,
    )
    return 0


def _format_status(status: dict[str, Any], *, compact: bool = False) -> list[str]:
    title = status.get("title") or status["feature"]
    lines = [f"Feature: {status['feature']} - {title}", f"Stage:   {status['stage']}"]
    if compact:
        lines = [f"{status['feature']}: {status['stage']} - {title}"]
    else:
        approvals = status["approvals"]
        design = approvals["design"]["by"] if approvals["design"] else "missing"
        build = approvals["build"]["by"] if approvals["build"] else "missing"
        lines.append(f"Gates:   design={design}, build={build}")
        counts = status.get("tasks")
        if counts:
            lines.append(
                "Tasks:   {total} total ({todo} todo, {in_progress} in progress, "
                "{done} done, {blocked} blocked)".format(**counts)
            )
        else:
            lines.append("Tasks:   unavailable (tasks.json is not valid yet)")
        latest = status.get("latest_run")
        if latest:
            lines.append(
                f"Latest:  {latest['kind']} {latest['result']} "
                f"({latest['run_id']}, exit {latest['exit_code']})"
            )
        else:
            lines.append("Latest:  no runs recorded")
        review = status.get("review", {})
        if review.get("present") and review.get("valid"):
            lines.append(
                f"Review:  {review.get('findings', 0)} findings, "
                f"{review.get('blockers', 0)} blockers"
            )
        else:
            lines.append("Review:  not available yet")
        if status.get("blockers"):
            lines.append("Blockers:")
            lines.extend(f"  - {item['message']}" for item in status["blockers"])
        else:
            lines.append("Blockers: none")
        if status.get("warnings"):
            lines.append("Warnings:")
            lines.extend(f"  - {warning}" for warning in status["warnings"])
    next_step = status["next"]
    lines.append(f"Next:    {next_step['summary']}")
    if next_step.get("command"):
        lines.append(f"         {next_step['command']}")
    return lines


def _cmd_check(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    state = load_state(root, args.slug)
    if state.stage == "blocked":
        raise StateError(
            "cannot validate artifacts while the feature is blocked",
            hint=f"run 'specter unblock {args.slug} --reason ...' first",
        )
    if args.artifact == "brief":
        text = _read_artifact(root, args.slug, "brief.md")
        brief_problems = brief_issues(text)
        if brief_problems:
            return _check_failed(args, "brief", brief_problems, state.stage)
        changed = False
        if state.stage == "draft":
            transition(state, "specified")
            save_state(root, state)
            changed = True
        human = ["brief check passed"]
        if changed:
            human.append("stage: draft -> specified")
        human.append(f"stage: {state.stage}")
        _emit(
            {"artifact": "brief", "issues": [], "stage": state.stage},
            json_mode=args.json,
            human=human,
        )
        return 0

    if args.artifact == "design":
        text = _read_artifact(root, args.slug, "design.md")
        design_problems = design_issues(text)
        if design_problems:
            return _check_failed(args, "design", design_problems, state.stage)
        _emit(
            {"artifact": "design", "issues": [], "stage": state.stage},
            json_mode=args.json,
            human=["design check passed", f"stage: {state.stage}"],
        )
        return 0

    if state.stage == "draft":
        raise StateError(
            "cannot validate the plan before the brief",
            hint=f"run 'specter check brief {args.slug}' first",
        )
    if state.stage not in {"specified", "planned"}:
        raise StateError(
            f"the plan is locked at stage {state.stage!r}",
            hint="plans can only be (re)validated before design approval",
        )
    plan_issues: list[str] = []
    try:
        design_text = _read_artifact(root, args.slug, "design.md")
    except ConfigError as exc:
        plan_issues.append(exc.message)
    else:
        plan_issues.extend(design_issues(design_text))
    try:
        raw_tasks = read_tasks_data(root, args.slug)
    except ConfigError as exc:
        plan_issues.append(exc.message)
    else:
        plan_issues.extend(tasks_issues(raw_tasks))
        if isinstance(raw_tasks, dict) and isinstance(raw_tasks.get("tasks"), list):
            non_todo = [
                str(task.get("id"))
                for task in raw_tasks["tasks"]
                if isinstance(task, dict) and task.get("status") != "todo"
            ]
            if non_todo:
                plan_issues.append(
                    "all tasks must start as 'todo' before approval; found non-todo: "
                    + ", ".join(non_todo)
                )
    if plan_issues:
        return _check_failed(args, "plan", plan_issues, state.stage)
    changed = False
    if state.stage == "specified":
        transition(state, "planned")
        save_state(root, state)
        changed = True
    human = ["plan check passed: design.md and tasks.json are valid"]
    if changed:
        human.append("stage: specified -> planned")
    human.append(f"stage: {state.stage}")
    _emit(
        {"artifact": "plan", "issues": [], "stage": state.stage},
        json_mode=args.json,
        human=human,
    )
    return 0


def _check_failed(
    args: argparse.Namespace, artifact_name: str, issues: list[str], stage: str
) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "ok": False,
                    "artifact": artifact_name,
                    "issues": issues,
                    "stage": stage,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(f"{artifact_name} check failed:", file=sys.stderr)
        for issue in issues:
            print(f"  - {issue}", file=sys.stderr)
    return 1


def _read_artifact(root: Path, slug: str, name: str) -> str:
    path = feature_file(root, slug, name)
    if not path.exists():
        raise ConfigError(
            f"{name} is missing for feature {slug!r}",
            hint="restore the artifact or recreate the feature",
        )
    reject_symlink(path, label=f"{slug}/{name}")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"could not read {slug}/{name}: {exc}") from exc


def _cmd_approve(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    state = load_state(root, args.slug)
    approval = approve(state, args.gate, args.by)
    save_state(root, state)
    human = [
        f"Recorded {args.gate} approval by {approval.by}",
        f"stage: {state.stage}",
    ]
    _emit(
        {
            "feature": args.slug,
            "gate": args.gate,
            "approved_by": approval.by,
            "approved_at": approval.at,
            "stage": state.stage,
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_build_start(args: argparse.Namespace, _command_args: list[str]) -> int:
    actor = require_actor(args.by, field="--by")
    root = find_project_root()
    state = load_state(root, args.slug)
    if state.stage != "approved":
        raise StateError(
            f"build start requires stage 'approved' (current: {state.stage!r})",
            hint=f"run 'specter approve {args.slug} --gate build --by NAME' first",
        )
    if "design" not in state.approvals or "build" not in state.approvals:
        raise StateError(
            "build start requires both design and build approvals",
            hint="record the missing gate first",
        )
    tasks_document = load_tasks(root, args.slug)
    if all_done(tasks_document):
        raise CheckFailed(
            "cannot start the build: every task is already done",
            hint="add a new task or revisit the plan",
        )
    started = start_first_eligible(tasks_document, now=utc_now())
    if started is not None:
        save_tasks(root, args.slug, tasks_document)
    active = (
        started.id
        if started is not None
        else next(
            (task.id for task in tasks_document.tasks if task.status == "in_progress"),
            None,
        )
    )
    if active is None:
        raise CheckFailed("cannot start the build: no task is eligible")
    transition(state, "building")
    state.build_started_by = actor
    state.build_started_at = state.updated_at
    save_state(root, state)
    human = [
        f"Build started by {actor}",
        f"stage: {state.stage}",
        f"active task: {active}",
    ]
    _emit(
        {
            "feature": args.slug,
            "stage": state.stage,
            "started_by": actor,
            "active_task": active,
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_task_set(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    state = load_state(root, args.slug)
    tasks_document = load_tasks(root, args.slug)
    current = find_task(tasks_document, args.task_id)
    if current.status == args.status:
        _emit(
            {
                "feature": args.slug,
                "task": current.id,
                "status": current.status,
                "stage": state.stage,
                "changed": False,
            },
            json_mode=args.json,
            human=[f"Task {current.id} is already {current.status}."],
        )
        return 0
    if state.stage != "building":
        raise StateError(
            f"task changes require stage 'building' (current: {state.stage!r})",
            hint=f"run 'specter build start {args.slug} --by NAME' first",
        )
    test_finished_at = (
        latest_passing_test_finished_at(root, args.slug) if args.status == "done" else None
    )
    task = change_status(
        tasks_document,
        args.task_id,
        args.status,
        now=utc_now(),
        test_finished_at=test_finished_at,
        reason=args.reason,
    )
    save_tasks(root, args.slug, tasks_document)
    built = False
    if args.status == "done":
        built = maybe_mark_built(root, state, tasks_document)
    state = load_state(root, args.slug)
    human = [f"Task {task.id} -> {task.status}", f"stage: {state.stage}"]
    if built:
        human.append("all tasks done and latest test passed: stage -> built")
    _emit(
        {
            "feature": args.slug,
            "task": task.id,
            "status": task.status,
            "stage": state.stage,
            "changed": True,
            "built": built,
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_run(args: argparse.Namespace, command_args: list[str]) -> int:
    root = find_project_root()
    state = load_state(root, args.slug)
    cwd = root
    if args.cwd:
        candidate = Path(args.cwd)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = ensure_within(root, candidate, label="--cwd")
        if not candidate.is_dir():
            raise UsageError(f"--cwd is not a directory: {args.cwd}")
        cwd = candidate
    config = load_config(root)
    result = run_command(
        command_args,
        cwd=cwd,
        timeout_seconds=config.timeout_seconds,
        max_output_bytes=config.max_output_bytes,
    )
    evidence = build_run_evidence(
        root, args.slug, kind=args.kind, expect=args.expect, result=result
    )
    evidence_path, log_path = write_run_evidence(root, args.slug, evidence, result)
    matched = bool(evidence["matched_expectation"])
    built = False
    warning: str | None = None
    if args.kind == "test" and result.result == "pass" and state.stage == "building":
        try:
            tasks_document = load_tasks(root, args.slug)
        except SpecterError as exc:
            warning = f"could not check for stage 'built': {exc.message}"
        else:
            if all_done(tasks_document):
                built = maybe_mark_built(root, state, tasks_document)
    state = load_state(root, args.slug)
    human = [
        f"{args.kind} run {evidence['run_id']}: {result.result} "
        f"({result.duration_ms} ms, exit {result.exit_code})",
        f"expected {args.expect}: {'matched' if matched else 'MISMATCH'}",
        f"stage: {state.stage}",
        f"evidence: {display_path(evidence_path, root)}",
        f"log:      {display_path(log_path, root)}",
    ]
    if built:
        human.append("all tasks done and test passed: stage -> built")
    if warning:
        human.append(f"warning: {warning}")
    payload: dict[str, Any] = {
        "ok": matched,
        **evidence,
        "stage": state.stage,
        "built": built,
        "evidence_path": display_path(evidence_path, root),
        "log_path": display_path(log_path, root),
    }
    if warning:
        payload["warning"] = warning
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print("\n".join(human))
    return 0 if matched else 1


def _cmd_verify(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    config = load_config(root)
    outcome = run_verification(root, config, args.slug)
    human = []
    if outcome.passed:
        human.append(f"Verification passed: {args.slug} is verified.")
    else:
        human.append(outcome.reason or "Verification failed.")
        human.append(f"stage: {outcome.stage_after}")
    if not outcome.already_verified:
        human.append("checks:")
        for check in outcome.checks:
            marker = "PASS" if check["ok"] else "FAIL"
            human.append(f"  {marker} {check['id']}: {check['detail']}")
        if outcome.evidence_path is not None:
            human.append(f"evidence: {display_path(outcome.evidence_path, root)}")
        if outcome.log_path is not None:
            human.append(f"log:      {display_path(outcome.log_path, root)}")
        if not outcome.passed:
            human.append(
                f"Next: resolve the findings, then run "
                f"'specter unblock {args.slug} --reason ...' and verify again."
            )
    payload: dict[str, Any] = {
        "ok": outcome.passed,
        "result": outcome.result,
        "stage_before": outcome.stage_before,
        "stage_after": outcome.stage_after,
        "reason": outcome.reason,
        "checks": outcome.checks,
        "run_ids": outcome.run_ids,
        "already_verified": outcome.already_verified,
        "evidence_path": (
            display_path(outcome.evidence_path, root) if outcome.evidence_path is not None else None
        ),
        "log_path": (
            display_path(outcome.log_path, root) if outcome.log_path is not None else None
        ),
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print("\n".join(human))
    return 0 if outcome.passed else 1


def _cmd_block(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    state = load_state(root, args.slug)
    block(state, args.reason, by=args.by)
    save_state(root, state)
    _emit(
        {
            "feature": args.slug,
            "stage": state.stage,
            "blocked_reason": state.blocked_reason,
            "blocked_from": state.blocked_from,
        },
        json_mode=args.json,
        human=[f"Feature {args.slug} blocked: {state.blocked_reason}", f"stage: {state.stage}"],
    )
    return 0


def _cmd_unblock(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    state = load_state(root, args.slug)
    unblock(state, args.reason, by=args.by)
    save_state(root, state)
    _emit(
        {
            "feature": args.slug,
            "stage": state.stage,
            "last_unblocked": state.last_unblocked,
        },
        json_mode=args.json,
        human=[f"Feature {args.slug} resumed at stage {state.stage}.", f"stage: {state.stage}"],
    )
    return 0


def _cmd_install_plugin(args: argparse.Namespace, _command_args: list[str]) -> int:
    target = install_target(args.target, cwd=Path.cwd())
    result = install_plugin(target, force=args.force)
    human = [
        f"Installed Opencode plugin bundle into {result.target}",
        f"  skills: {result.skills}",
        f"  agents: {result.agents}",
        f"  templates: {result.templates}",
        f"  written: {len(result.installed)}",
        f"  unchanged: {len(result.unchanged)}",
        "",
        "Restart or reload Opencode, then invoke a skill such as @specter-init.",
    ]
    if result.conflicts_replaced:
        human.insert(4, f"  replaced conflicts: {len(result.conflicts_replaced)}")
    _emit(
        {
            "target": result.target,
            "skills": result.skills,
            "agents": result.agents,
            "templates": result.templates,
            "installed": result.installed,
            "unchanged": result.unchanged,
            "conflicts_replaced": result.conflicts_replaced,
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_grill_start(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    session = start_session(
        root,
        intent=args.intent,
        owner=args.owner,
        source_ref=args.source_ref,
    )
    item = next_question(session)
    path = grill_session_dir(root, session["session_id"]) / "session.json"
    human = [
        f"Started grill session {session['session_id']}",
        f"  owner:  {session['owner']['name']}",
        f"  intent: {session['intent']}",
    ]
    if item is not None:
        human.extend(["", f"Next question ({item.id}): {item.prompt}"])
    _emit(
        {
            "session_id": session["session_id"],
            "session_path": display_path(path, root),
            "intent": session["intent"],
            "next_question": question_payload(item),
            "progress": grill_progress(session),
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_grill_next(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    session = load_session(root, args.session)
    item = next_question(session)
    payload = {
        "session_id": session["session_id"],
        "done": item is None,
        "question": question_payload(item),
        "progress": grill_progress(session),
        "open_questions": sorted(session.get("open_questions", [])),
    }
    if item is None:
        human = ["All required questions are answered.", "Next: specter grill check --json"]
    else:
        human = [f"Question ({item.id}): {item.prompt}"]
        if item.follow_up:
            human.append("Follow-up: " + item.follow_up)
    _emit(payload, json_mode=args.json, human=human)
    return 0


def _cmd_grill_record(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    result = record_answer(
        root,
        args.session,
        args.question,
        args.answer,
        open_question=args.open,
    )
    session = result["session"]
    upcoming = result["next"]
    human = [f"Recorded {args.question} for {session['session_id']}"]
    if args.open:
        human.append("  marked open; the session cannot be finalized until it is answered")
    if upcoming is not None:
        human.append(f"Next question ({upcoming.id}): {upcoming.prompt}")
    _emit(
        {
            "session_id": session["session_id"],
            "question": args.question,
            "open": args.open,
            "next_question": question_payload(upcoming),
            "progress": grill_progress(session),
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_grill_review(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    findings: list[dict[str, object]] = []
    if args.findings_file:
        path = Path(args.findings_file).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise ConfigError(f"could not read findings file: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ConfigError(f"findings file is not valid JSON: {exc.msg}") from exc
        if not isinstance(payload, list):
            raise ConfigError("findings file must contain a JSON array")
        findings = payload
    result = record_review(
        root,
        args.session,
        reviewer=args.reviewer,
        overall=args.overall,
        findings=findings,
        accepted_by=args.accepted_by,
        accepted_reason=args.accepted_reason,
    )
    review = result["review"]
    human = [
        f"Recorded {review['overall']} review for {args.session}",
        f"  reviewer: {review['reviewer']}",
        f"  findings hash: {review['findings_hash']}",
    ]
    if review["accepted_by"]:
        human.append(f"  accepted by {review['accepted_by']}: {review['accepted_reason']}")
    _emit(
        {
            "session_id": args.session,
            "review": review,
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_grill_check(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    checked = check_session(root, args.session)
    session = checked["session"]
    payload = {
        "session_id": session["session_id"],
        "ok": checked["ok"],
        "status": checked["status"],
        "findings": checked["findings"],
        "spec_hash": checked["spec_hash"],
        "security_privacy_hash": checked["security_privacy_hash"],
        "review": checked["review"],
        "work_order_id": checked["work_order_id"],
        "next_question": question_payload(checked["next"]),
        "progress": checked["progress"],
        "open_questions": sorted(session.get("open_questions", [])),
    }
    if checked["ok"]:
        human = [
            f"Grill session {session['session_id']} is ready.",
            f"  spec hash: {checked['spec_hash']}",
            f"  security/privacy hash: {checked['security_privacy_hash']}",
            f"  review: {(checked['review'] or {}).get('overall', 'not recorded')}",
            "",
            "Ask the owner to approve exactly these hashes, then run:",
            f"  specter grill finalize --session {session['session_id']} "
            f"--by <owner> --confirm-hash {checked['spec_hash']} "
            f"--confirm-security-hash {checked['security_privacy_hash']}",
        ]
    else:
        human = [f"Grill session {session['session_id']} is not ready:"]
        for finding in checked["findings"]:
            human.append(
                f"  {finding['severity'].upper():5} {finding['code']}: {finding['message']}"
            )
        if checked["review"] is None:
            human.append("Before asking for approval, record the adversarial review:")
            human.append(
                f"  specter grill review --session {session['session_id']} "
                "--overall PASS --findings-file <findings.json>"
            )
    _emit(payload, json_mode=args.json, human=human)
    return 0 if checked["ok"] else 1


def _cmd_grill_finalize(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    result = finalize_session(
        root,
        args.session,
        by=args.by,
        confirm_hash=args.confirm_hash,
        confirm_security_hash=args.confirm_security_hash,
    )
    relative = display_path(result["order_directory"], root)
    state = "already approved" if result["already_approved"] else "approved"
    human = [
        f"Work order {result['work_order_id']} {state} at {relative}",
        f"  spec hash: {result['spec_hash']}",
        f"  security/privacy hash: {result['security_privacy_hash']}",
        "",
        f"Next: specter work-order validate --path {relative}/work-order.json",
    ]
    _emit(
        {
            "session_id": result["session_id"],
            "work_order_id": result["work_order_id"],
            "order_directory": relative,
            "work_order_path": relative + "/work-order.json",
            "spec_hash": result["spec_hash"],
            "security_privacy_hash": result["security_privacy_hash"],
            "already_approved": result["already_approved"],
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_ledger_verify(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = contract_root(Path.cwd())
    path = ledger_file(root) if not args.path else Path(args.path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    findings = verify_ledger(path)
    payload = {
        "ok": not findings,
        "path": display_path(path, root),
        "findings": findings,
    }
    if findings:
        human = [f"Ledger verification failed: {path}"]
        human.extend(
            f"  {finding['code']} line {finding['line']}: {finding['message']}"
            for finding in findings
        )
    else:
        human = [f"Ledger is consistent: {path}"]
    _emit(payload, json_mode=args.json, human=human)
    return 0 if not findings else 1


def _cmd_verify_work_order(args: argparse.Namespace, _command_args: list[str]) -> int:
    result = run_work_order_gate(
        Path(args.work_order),
        Path(args.repo),
        evidence_path=Path(args.evidence) if args.evidence else None,
        evidence_out=Path(args.evidence_out),
    )
    human = [
        f"Work-order gate: {result['gate'].upper()}",
        f"  order: {result['work_order_path']}",
    ]
    if result["work_order_id"]:
        human.append(f"  id:    {result['work_order_id']}")
    for check in result["checks"]:
        marker = "OK  " if check["ok"] else "FAIL"
        human.append(f"  {marker} {check['id']}: {check['detail']}")
    if result.get("evidence_out"):
        human.append(f"  evidence: {result['evidence_out']}")
    _emit(
        {
            "ok": result["ok"],
            "gate": result["gate"],
            "work_order_id": result["work_order_id"],
            "work_order_path": result["work_order_path"],
            "spec_hash": result["spec_hash"],
            "checks": result["checks"],
            "commands": [
                {
                    "id": command["id"],
                    "argv": command["argv"],
                    "exit_code": command["exit_code"],
                    "result": command["result"],
                    "expected": command["expected"],
                    "duration_ms": command["duration_ms"],
                    "timed_out": command["timed_out"],
                    "stdout_sha256": command["stdout_sha256"],
                    "stderr_sha256": command["stderr_sha256"],
                }
                for command in result["commands"]
            ],
            "evidence_out": result.get("evidence_out"),
        },
        json_mode=args.json,
        human=human,
    )
    return 0 if result["ok"] else 1


def _cmd_handoff(args: argparse.Namespace, _command_args: list[str]) -> int:
    result = run_handoff(
        Path(args.repo),
        Path(args.work_order),
        tracker_name=args.tracker,
        dry_run=not args.execute,
        out=Path(args.out) if args.out else None,
        comment=args.comment,
        confluence=args.confluence,
    )
    mode = "dry run" if result["dry_run"] else "created"
    human = [
        f"Handoff {mode} for {result['work_order_id']} via {result['tracker']}",
        f"  item:   {result['item']['key']} {result['item']['url']}",
        f"  branch: {result['branch_plan']['branch']} -> {result['branch_plan']['base']}",
    ]
    if result["confluence_url"]:
        human.append(f"  page:   {result['confluence_url']}")
    if result["record_path"]:
        human.append(f"  record: {result['record_path']}")
    _emit(
        {
            "tracker": result["tracker"],
            "dry_run": result["dry_run"],
            "work_order_id": result["work_order_id"],
            "item": result["item"],
            "marker": result["marker"],
            "branch_plan": result["branch_plan"],
            "confluence_url": result["confluence_url"],
            "record_path": str(result["record_path"]) if result["record_path"] else None,
            "payload": result["payload"],
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_compile(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = find_project_root()
    result = compile_feature(
        root,
        feature=args.feature,
        owner=args.owner,
        repository=args.repository,
        base_branch=args.base_branch,
        tracker=args.tracker,
        approved_by=args.approved_by,
        project_key=args.project_key,
        issue_type=args.issue_type,
        labels=args.label,
        components=args.component,
        code_host=args.code_host,
        branch_pattern=args.branch_pattern,
        pr_target=args.pr_target,
        confluence_space=args.confluence_space,
        page_title=args.page_title,
        out=Path(args.out) if args.out else None,
        force=args.force,
    )
    relative = display_path(result["order_directory"], root)
    human = [
        f"Compiled {result['work_order_id']} at {relative}",
        f"  spec hash:  {result['spec_hash']}",
        f"  security/privacy hash: {result['security_privacy_hash']}",
        f"  criteria:   {result['acceptance_criteria']}",
        f"  commands:   {result['commands']}",
        "",
        f"Next: specter work-order validate --path {relative}/work-order.json",
    ]
    _emit(
        {
            "work_order_id": result["work_order_id"],
            "order_directory": relative,
            "work_order_path": relative + "/work-order.json",
            "spec_hash": result["spec_hash"],
            "security_privacy_hash": result["security_privacy_hash"],
            "acceptance_criteria": result["acceptance_criteria"],
            "commands": result["commands"],
        },
        json_mode=args.json,
        human=human,
    )
    return 0


def _cmd_work_order_validate(args: argparse.Namespace, _command_args: list[str]) -> int:
    path = Path(args.path).expanduser()
    data = load_work_order(path)
    findings = validate_work_order(data, path=path)
    if args.json:
        print(json.dumps(findings, indent=2, ensure_ascii=False))
    elif findings:
        for finding in findings:
            print(f"{finding['path']}: {finding['code']}: {finding['message']}")
    else:
        print(f"work order is valid: {path}")
    return 1 if findings else 0


def _cmd_doctor(args: argparse.Namespace, _command_args: list[str]) -> int:
    root = doctor_root(Path.cwd())
    checks = diagnose(root)
    errors = has_errors(checks)
    if args.json:
        print(
            json.dumps(
                {"ok": not errors, "root": str(root), "checks": checks},
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(f"specter doctor: {root}")
        for check in checks:
            marker = {"ok": "OK  ", "warning": "WARN", "error": "FAIL"}[check["status"]]
            print(f"{marker} {check['check']}: {check['detail']}")
        print("result:", "problems found" if errors else "healthy")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
