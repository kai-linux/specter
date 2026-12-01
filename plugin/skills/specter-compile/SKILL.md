---
name: specter-compile
description: Compile an approved local feature into a Specter work order after both local gates pass.
---

# Specter Compile

## Purpose

Turn a locally planned feature (`.specter/local/features/<slug>/`) into an
immutable work order under `.specter/orders/<id>/`. The compiler extracts the
acceptance criteria and test plan, writes the spec bundle, and records the owner
approval hash.

## Required inputs

- The feature slug.
- The intent owner's name.
- The repository URL or path and the base branch.
- The tracker: `jira`, `github`, or `file`.
- For Jira: the project key, and optionally the issue type, labels, components,
  Confluence space, and page title.
- If the owner is not the local build approver: an explicit approver override.

Do not invent a tracker, project key, repository, or approver.

## Exact CLI calls

Use the `specter` CLI. Do not simulate its output.

```bash
specter status <slug> --json
specter compile --feature <slug> --owner "<owner>" \
  --repository "<url-or-path>" --base-branch <branch> \
  --tracker jira|github|file [--project-key <key>] --json
specter work-order validate --path <order>/work-order.json --json
specter ledger verify --json
```

If the local feature has no build approval, stop and ask the owner to run:

```bash
specter approve <slug> --gate build --by "<name>"
```

## Gates

- Both local gates (design and build) must already be approved; never approve
  them on the owner's behalf.
- Show the owner the generated work order ID, spec hash, security/privacy hash,
  acceptance criteria, and test commands before any handoff.
- Do not run `handoff`, create a tracker item, or push anything from this skill.
- Do not edit the compiled order, its artifacts, or either hash.
- Never pass `--force` to overwrite an existing order without explicit owner
  confirmation.

## Stop conditions

Stop and report when:

- the feature, brief, design, tasks, or local approvals are missing;
- the brief has no acceptance criteria, non-goals, or constraints;
- Jira is selected without a project key;
- the compiled order fails `work-order validate`;
- the order already exists;
- a secret or personal data would be written into the public artifacts.

## Failure handling

- `specter status` fails: report the missing project or feature; do not guess.
- `specter compile` fails: quote the finding, fix the local artifacts only with
  the owner's agreement, then rerun.
- Validation fails: do not hand off the order; report the exact finding path.
- The ledger check fails: stop and escalate; do not rebuild the chain by hand.
