---
name: Specter Next
description: Read the specter status JSON, choose exactly one next action, run it, and stop. Use when the developer asks "what is next" or wants one workflow step.
---

# Specter Next

## Purpose

Move the active feature forward by exactly one step, using the CLI's
deterministic `next` guidance instead of guessing.

## Required inputs

- A feature slug. If the developer did not name one, run
  `specter status --json`.
- If there is exactly one feature, use it. If there are no features or more
  than one, stop and ask which feature to work on.

## Steps

1. Run `specter status <slug> --json`.
2. Read `next.action`, `next.summary`, and `next.command`.
3. If the stage is `blocked`, stop and ask the human for the reason to unblock;
   never invent a reason.
4. Dispatch by action:
   - `write_brief` -> `specter-spec`
   - `write_plan` -> `specter-plan`
   - `approve_design` or `approve_build` -> stop and ask the human to approve
     explicitly. Show the exact `specter approve` command from the status.
   - `start_build`, `start_task`, `run_red`, `run_green`, `finish_task` ->
     `specter-build`
   - `verify` -> `specter-verify`
   - `unblock` -> stop and ask the human for the reason.
   - `fix_tasks` or `resolve_blocked_tasks` -> report the blockers and stop.
   - `done` -> report that no action is required.
5. Run only the selected step or skill, then stop and report the new stage and
   the new next action. Do not loop automatically.

## Exact CLI calls

```text
specter status --json
specter status <slug> --json
```

Use the command in `next.command` when it is present. Do not rewrite it.

## Gates

- Design and build approvals are human actions. Never run `specter approve`
  unless the human explicitly instructed it in this turn and named themselves.
- Do not enter `building` without a recorded build approval.

## Stop conditions

- Stop when the next action is an approval, an unblock, or an ambiguity.
- Stop if the JSON reports `tasks_error`, a corrupt state/config error, or an
  unknown action.
- Stop after one step even if more work remains.

## Failure handling

- If the CLI exits 2, report the message and the current stage; do not edit
  state or config to get around it.
- If a selected skill fails a check, let that skill report its failure. Do not
  switch to an earlier stage or bypass a gate.
