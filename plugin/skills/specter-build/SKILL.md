---
name: Specter Build
description: Implement one approved task at a time with tests first, capturing red and green evidence. Use when the feature stage is approved or building and both gates are recorded.
---

# Specter Build

## Purpose

Implement the approved plan one task at a time. The CLI enforces the build gate,
dependency order, and a **task-level** test gate: a passing run after the task
started is required to mark it done. The CLI does not prove that a red run came
first; record the red run anyway, and the reviewer checks the evidence.
Contract mode (`specter verify-work-order`) enforces the full red/green proof.

## Required inputs

- Feature stage `approved` or `building`.
- A recorded design approval and a recorded build approval.
- A human name for `build start` (only when entering the build stage).

## Steps

1. Run `specter status <slug> --json`.
2. Verify both `approvals.design` and `approvals.build` are present. If either is
   missing, stop and ask the human to approve explicitly with the exact command
   shown by the status. Never approve a gate yourself.
3. If the stage is `approved`, run
   `specter build start <slug> --by "<human name>" --json`. This records the
   human who started the build and starts the first eligible task.
4. Read `next.action` and `active_task`. If behavior is unclear, ask the human;
   do not invent scope.
5. For the active task:
   - Dispatch the `builder` subagent with the task, its acceptance criteria,
     the design, and the files in scope.
   - Make sure a failing test is written and recorded first. Use
     `specter run <slug> --kind test --expect fail -- <test command>` and
     confirm `ok: true`.
   - Implement the smallest change that satisfies the task.
   - Run `specter run <slug> --kind test --expect pass -- <test command>` and
     confirm `ok: true`.
   - Run `specter task set <slug> <task id> --status done`.
6. Report the evidence run ids, changed files, and the new stage. Stop after one
   task unless the human explicitly asks to continue.

## Exact CLI calls

```text
specter status <slug> --json
specter build start <slug> --by "<human name>" --json
specter run <slug> --kind test --expect fail -- <test command>
specter run <slug> --kind test --expect pass -- <test command>
specter task set <slug> <task id> --status done
```

## Gates

- `build start` requires the human build approval; do not fake it.
- Do not start a task out of dependency order or expand the approved plan.
- Do not mark a task done without a passing test recorded after the task
  started.
- If a task must be added or reordered, stop and ask the human to revisit the
  plan; the plan is locked after approval.

## Stop conditions

- Stop on a failing expectation, a missing test command, a blocked task, or any
  exit code 2.
- Stop after completing one task and report the next action.
- Stop if unrelated code changes are needed; that is a scope decision.

## Failure handling

- A red run that unexpectedly passes means the test does not prove the missing
  behavior; revise the test with the human.
- A green run that fails means the implementation is incomplete; do not mark the
  task done.
- Never edit evidence, logs, `state.json`, or acceptance criteria to pass.
- Never commit, push, or open a pull request.
