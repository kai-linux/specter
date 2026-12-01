---
name: Specter Status
description: Show a feature's stage, approvals, task counts, latest run, review, blockers, and next action. Use for a read-only progress report.
---

# Specter Status

## Purpose

Give the developer an accurate, read-only report of the delivery state.

## Required inputs

- Optional feature slug. Without one, report every feature.

## Steps

1. Run `specter status --json` for all features, or
   `specter status <slug> --json` for one feature.
2. Report, in this order:
   - feature and title;
   - stage;
   - design and build approvals;
   - task counts and the active task;
   - latest run and its result;
   - review summary (findings and blockers);
   - every blocker and warning;
   - the single `next` summary and exact command.
3. If the feature is blocked, show the recorded blocked reason and the
   unblocking command. Do not unblock it.
4. If the status JSON reports a corrupt or invalid artifact, say so and suggest
   `specter doctor`; do not repair it silently.

## Exact CLI calls

```text
specter status --json
specter status <slug> --json
specter doctor --json
```

## Gates

No gate is changed by this skill. It is read-only.

## Stop conditions

- Stop after the report.
- If there are no features, say so and show `specter new`.
- If multiple features exist and the human needs one next step, ask which one.

## Failure handling

- If the CLI exits 2, report the configuration/state error; do not edit files to
  work around it.
- Never claim a stage, approval, or test result that is not present in the JSON.
