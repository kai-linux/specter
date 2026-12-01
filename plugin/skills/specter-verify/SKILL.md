---
name: Specter Verify
description: Dispatch an independent reviewer, write review.json, run specter verify, and report the checks. Use when all tasks are done and the feature is built.
---

# Specter Verify

## Purpose

Prove that the feature meets its brief with fresh evidence, a blocker-free
independent review, and the CLI's verification pipeline.

## Required inputs

- Feature stage `built` (or `building` with every task done, which `verify` can
  promote after fresh green evidence).
- A valid `review.json` from an independent reviewer.
- Configured test and lint commands in `.specter/local/config.json`.

## Steps

1. Run `specter status <slug> --json`. Confirm every task is `done`; if not,
   stop and use `specter-build`.
2. Dispatch the `reviewer` subagent with a read-only brief: the feature brief,
   design, tasks, changed source files, test files, and evidence paths. Ask it to
   check acceptance coverage with a criterion-to-assertion table, test quality,
   design adherence, evidence integrity, secret patterns, security (including
   authorization, tenant ownership, and untrusted input), and privacy. It must
   write only `.specter/local/features/<slug>/review.json`. A privacy result of
   `N/A` must name the inspected scope and why it does not apply.
3. Inspect `review.json` for at least one `blocker` finding. If blockers exist,
   stop before verify and report them; do not hide or downgrade them.
4. Run `specter verify <slug> --json`. Verification runs the configured test
   and lint commands itself and does not trust older logs.
5. Report the result and every check:
   - on success: stage `verified`, fresh run ids, and evidence paths;
   - on failure: the failed check ids, the blocked reason, and the evidence/log
     paths. Do not unblock; hand off to `specter-fix` if the human wants a
     repair.

## Exact CLI calls

```text
specter status <slug> --json
specter verify <slug> --json
```

## Gates

- Verification needs both recorded human approvals. If they are missing, stop
  and report the missing gate; never create one.
- A blocker finding always fails verification.
- Do not edit source, tests, artifacts, or evidence while acting as the
  reviewer's scribe.

## Stop conditions

- Stop after a successful verification.
- Stop on any failed check; a failed verify blocks the feature by design.
- Stop if `review.json` is missing or invalid; write a valid independent review
  first, using the human's decision for any disputed finding.

## Failure handling

- Exit 1: read the failed check ids in the JSON and the evidence record.
  Report them; do not retry blindly.
- Exit 2: the stage or config is wrong (for example, not built or blocked).
  Report the exact message and stop.
- Do not rerun a failing test until it passes just to clear a check; fix the
  cause first.
