---
name: specter-verify-work-order
description: Run the headless post-run gate for an approved work order and report the result without editing code.
---

# Specter Verify Work Order

## Purpose

Run the deterministic post-run gate for an approved work order: verify the spec
hash and the separate security/privacy hash, run every approved command fresh,
enforce red-before-green evidence, check test-file integrity, and scan artifacts
and logs for secrets.

## Required inputs

- The approved work order path, inside the repository.
- The repository root.
- The red/green evidence JSON produced by the execution layer.
- A destination for `verification.json`.

Do not invent evidence, timestamps, test hashes, or command results.

## Exact CLI calls

Use the `specter` CLI. Do not simulate its output.

```bash
specter verify-work-order --work-order <order>/work-order.json \
  --repo . --evidence <evidence.json> \
  --evidence-out <verification.json> --json
specter ledger verify --json
```

## Gates

- Fail closed: any failed check means the work order is not verified.
- Never edit tests, evidence, timestamps, hashes, or the work order to make the
  gate pass.
- Never merge, commit, push, or approve on the owner's behalf.
- Report each failed check by ID and detail; do not summarize a failure away.
- A missing red run, a green-only history, or a changed test file is a hard
  failure.

## Stop conditions

Stop and report when:

- the work order or evidence is missing or invalid;
- the spec hash does not match the artifact contents;
- the security/privacy hash does not match the approved `SP-*` block;
- an approved command times out or exits unexpectedly;
- red/green evidence is missing, out of order, or for the wrong command;
- a test file changed after the green run;
- a secret pattern appears in artifacts, output, or evidence;
- the ledger chain is broken.

## Failure handling

- Gate failure: report the failing check IDs and the evidence path; escalate to
  the owner or execution layer. Do not retry with altered evidence.
- Command timeout: report the command and timeout; do not raise the limit
  without owner approval.
- Missing evidence: stop; the execution layer must produce it first.
- The verifier itself fails: report the exit code and error; do not claim a
  pass.
