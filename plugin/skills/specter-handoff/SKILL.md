---
name: specter-handoff
description: Validate an approved work order and hand it to a tracker, dry-run first and execute only with explicit confirmation.
---

# Specter Handoff

## Purpose

Validate an approved work order, show the tracker payload and pointer block,
and create the tracker item only after the owner explicitly confirms. The work
order remains the source of truth; the tracker item holds a summary and a
pointer.

## Required inputs

- The approved work order path, inside the repository.
- The repository root.
- The tracker destination (`jira`, `github`, or `file`).
- For Jira: `JIRA_BASE_URL`, `JIRA_EMAIL`, and `JIRA_API_TOKEN` in the
  environment. Never ask the owner to paste a token into the conversation.
- For Confluence: the `CONFLUENCE_*` environment variables and a configured
  space.
- The branch pattern and PR target from the order.

If the work order is not approved, or its spec or security/privacy hash does not match the
artifacts, stop before any tracker call.

## Exact CLI calls

Use the `specter` CLI. Do not simulate its output.

```bash
specter work-order validate --path <order>/work-order.json --json
specter ledger verify --json
specter handoff --work-order <order>/work-order.json --repo . \
  --tracker jira|github|file --json
```

This first call is a dry run. Show the owner the item summary, the
`specter-work-order` pointer, its hash, and the branch plan. Only after an
explicit "yes, execute" confirmation, run the same command with `--execute`:

```bash
specter handoff --work-order <order>/work-order.json --repo . \
  --tracker jira|github|file --execute --json
```

## Gates

- Never pass `--execute` without the owner's explicit confirmation of the
  dry-run payload.
- Never create branches, commits, pull requests, or merges; the execution layer
  owns those actions.
- Never print, store, or repeat credentials; show only missing variable names.
- Do not edit the work order after approval; a change requires a new hash and a
  new owner approval.

## Stop conditions

Stop and report when:

- the work order is missing, invalid, or not approved;
- the spec hash or security/privacy hash does not match the approved values;
- the required tracker environment variables are missing;
- the dry-run payload lacks the pointer block or contains the wrong hash;
- the tracker returns a status code or field error;
- a secret would be written to the tracker, logs, or evidence.

## Failure handling

- Dry run fails: report the finding and do not retry with `--execute`.
- Live tracker call fails: quote the HTTP status and field name, never the
  credentials or response body, and leave the order un-handed-off.
- The owner is unsure: keep the dry-run record and stop.
- The ledger check fails: escalate; do not hand off on a broken audit chain.
