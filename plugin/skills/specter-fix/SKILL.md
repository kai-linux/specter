---
name: Specter Fix
description: Repair a feature after failed verification with at most three targeted attempts. Use only when verification blocked the feature and the human asks to fix it.
---

# Specter Fix

## Purpose

Repair the specific causes of a failed verification without weakening the
brief, tests, review, or evidence. This skill is intentionally bounded to three
attempts.

## Required inputs

- A feature in stage `blocked` with a verification failure reason.
- The verification evidence record and the failed check ids.
- Human permission to make the repair.
- A human-provided unblock reason and name.

## Steps

1. Run `specter status <slug> --json` and read `blocked_reason`, the latest
   verification evidence, and its failed checks.
2. Summarize the failures for the human. Propose the smallest repair. Do not
   start if the failure is a missing gate or a disputed reviewer blocker; those
   need a human decision first.
3. For attempt 1, then 2, then 3 (never more):
   - Make a minimal change that addresses the failed checks. Do not edit
     acceptance criteria, delete tests, edit evidence/logs, or disable a lint
     rule to make a check pass.
   - Run the relevant tests locally; record evidence with `specter run` when it
     helps the audit.
   - Ask the human for the unblock reason, then run
     `specter unblock <slug> --reason "<human reason>" --by "<human name>"`.
   - Run `specter verify <slug> --json`.
   - If verification passes, stop and report the verified stage. If it fails,
     increment the attempt and continue only while attempts remain.
4. After three failed attempts, stop. Report the remaining failed checks and
   recommend a human design/scope decision. Leave the feature blocked.

## Exact CLI calls

```text
specter status <slug> --json
specter unblock <slug> --reason "<reason>" --by "<human name>"
specter verify <slug> --json
```

## Gates

- Never approve a gate in this skill.
- The unblock reason must come from the human. Do not invent one.
- Never suppress a failing check by editing the validator, state, or evidence.

## Stop conditions

- Stop immediately when verification passes.
- Stop after three attempts with the feature still blocked.
- Stop if the fix requires a new task, a changed acceptance criterion, or a
  broader design change; those require revisiting the plan with the human.

## Failure handling

- Record what changed and the exact check output for each attempt.
- If a test is genuinely wrong, explain why and ask the human before changing
  it; changing a test to match a bug is not a fix.
- Do not commit, push, or open a pull request.
