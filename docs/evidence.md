# Evidence, hashes, and the ledger

Specter's promise is not that the model says it verified the work; it is that a
reviewer can inspect what ran, in what order, against which artifacts. This
page is the operator's guide to that evidence. The CLI produces and checks it;
this document explains what it means and how to recover when a gate fails.

## Where evidence lives

| Artifact | Location | Written by |
|---|---|---|
| One command run | `.specter/local/features/<slug>/evidence/<run-id>.json` | `specter run`, `specter verify` |
| Human-readable run log | `.specter/local/features/<slug>/runs/<run-id>.log` | same |
| Whole verification pass | `.specter/local/features/<slug>/evidence/<run-id>.json` (`kind: verify`) | `specter verify` |
| Contract gate result | `.specter/orders/<id>/verification.json` | `specter verify-work-order` |
| Red/green input | the `--evidence` file supplied by the execution layer | execution layer |
| Audit chain | `.specter/ledger.jsonl` | approval, handoff, and verification commands |

Run ids are UTC timestamps plus random hex (`20261201T100000Z-a1b2c3`), so the
directory sorts chronologically. Evidence is written atomically; the log is
written first, so an evidence record never points at a missing log.

## A run record

Every `specter run` writes one JSON record. The important fields:

| Field | Meaning |
|---|---|
| `command` | The argv list that ran, after secret redaction |
| `cwd` | Working directory, relative to the project root |
| `expect` / `result` / `matched_expectation` | What was expected, what happened, and whether they agree |
| `exit_code` | Process exit code; `124` timeout, `126` not executable, `127` not found |
| `started_at` / `finished_at` / `duration_ms` | UTC timestamps and wall-clock duration |
| `stdout_sha256` / `stderr_sha256` | SHA-256 of the captured, redacted output |
| `stdout_bytes` / `stderr_bytes` | Original captured size, even when the stored log is truncated |
| `truncated` / `stdout_truncated` / `stderr_truncated` | Whether the configured output cap was hit |
| `redactions` | How many secret matches were replaced before storage |
| `timed_out` / `error` / `decoding_errors` | Failure detail that would otherwise be lost |
| `artifacts` | SHA-256 of `brief.md`, `design.md`, and `tasks.json` at run time |

The log is for humans and is never the source of truth for a check. The JSON
record is. Output is truncated at the configured limit and scanned for common
secret patterns before it reaches disk; a secret pattern in the scanned text is
reported as a redaction, not copied.

`specter verify` writes a second kind of record with `kind: verify`. It carries
`checks` (one entry per gate), `run_ids` (the fresh test and lint runs), the
stage before and after, and `blocked_reason` when the pass failed.

## TDD evidence

The protocol is: prove the test fails for the right reason, make the smallest
change, prove it passes, and keep the test file unchanged between the two runs.

**Local feature loop.** `specter-build` records:

```bash
specter run <slug> --kind test --expect fail -- py.test tests/test_feature.py -q
# ... implementation ...
specter run <slug> --kind test --expect pass -- py.test tests/test_feature.py -q
```

The local CLI enforces a passing run that finished after the task started before
it allows `specter task set ... --status done`. It does not reconstruct whether
a red run preceded the implementation; that ordering is the skill's discipline
and the reviewer's job. A red run that unexpectedly passes means the test does
not prove the missing behavior.

**Contract work order.** `specter verify-work-order` is strict. When
`test_plan.red_green_required` is true, it requires, for every TDD command:

1. at least one `result: "fail"` run and one `result: "pass"` run;
2. the red run's `finished_at` at or before the green run's `started_at`;
3. the same `command_id` for both runs;
4. `evidence.work_order_id` and `evidence.spec_hash` matching the order;
5. `test_files` hashes that still match the checked-out files, and the same
   test file hash in the red and green runs.

A missing red run, a green-only history, an out-of-order pair, or a changed test
file is a hard failure. The gate does not accept a note, a screenshot, or the
agent's prose as a substitute.

## Verification passes

`specter verify <slug>` checks, in order:

- both human approvals are recorded;
- `tasks.json` is valid and every task is done;
- `review.json` exists, is valid, and has no `blocker` finding;
- feature paths are contained and not symlinked out of the feature directory;
- the configured test command runs fresh and passes;
- the configured lint command runs fresh and passes (or lint is not configured);
- the feature artifacts contain no known secret pattern.

A failed check leaves the stage `blocked` with a reason that names the failed
check ids. The pass itself is recorded as evidence, including the run ids, so a
later reader can tell which command produced which result.

`specter verify-work-order` is a separate gate. It validates the work order,
verifies `approval.spec_hash` against the artifact contents in `--repo`, checks
`approval.security_privacy_hash` against the current `security_privacy` block, runs
every approved command fresh, checks the red/green and test-integrity rules
above, scans artifacts and logs for secrets, checks that every acceptance
criterion is mapped to a command, and writes `verification.json` with the
outcome and failed check ids. It fails closed.

## Hashes

| Hash | Covers | Changes when |
|---|---|---|
| `approval.spec_hash` | The canonical spec bundle: goal, non-goals, acceptance criteria, test plan, and artifact hashes, serialized as sorted-key compact JSON with LF | Any covered content or artifact changes |
| `approval.security_privacy_hash` | The `security_privacy` (`SP-*`) block, using the same canonical serialization | An obligation, concern, mitigation, or severity changes |
| `artifacts` in a run record | `brief.md`, `design.md`, `tasks.json` at run time | The feature artifacts change |
| `test_files` in contract evidence | The named test files at the red and green runs | A test is edited |
| `prev_hash` / `hash` in the ledger | The previous entry and the current entry body | Any earlier entry is edited or removed |

The spec hash and the security/privacy hash are what the owner approves. A
changed criterion, test plan, or scope changes the spec hash; a changed `SP-*`
block changes the security/privacy hash. Either change needs a new owner
approval; an old approval cannot be reused. The verifier compares the hash to the artifact contents, so a tracker
edit or a speculative file rewrite is caught.

Hashes prove consistency, not truth. They cannot prove that a passing test is
meaningful, that the author is who they claim, or that an agent did not write
the evidence. That is why the reviewer reads the tests and why the ledger is an
audit aid, not a signature.

## The audit ledger

Every work-order approval, handoff, and post-run verification, plus every
recorded grill review, appends one JSON line to `.specter/ledger.jsonl`. Each
entry has `seq`, `created_at`, `event`, `payload`, `prev_hash`, and `hash`; the
hash covers the entry body and the previous hash. The configured events are:

- `grill.reviewed` — reviewer, overall result, findings hash, both spec hashes,
  and whether an owner accepted a non-PASS result;
- `work_order.approved` — work-order id, spec hash, security/privacy hash,
  approver, source;
- `work_order.handed_off` — tracker, item key or URL, dry-run flag;
- `work_order.verification` — gate result and failed check ids.

The ledger stores identifiers, hashes, and outcomes only. It never stores spec
bodies, credentials, or raw command output.

```bash
specter ledger verify --json
```

A broken chain or a sequence gap is reported, and a missing ledger is a finding.
An existing but empty ledger verifies as an empty chain. Truncating the tail
cannot be detected without an external anchor, so commit the ledger, or store
its head hash elsewhere, if that matters for your threat model.

## Recovery

| Symptom | What to do |
|---|---|
| `specter verify` reports a failed check | Read the check id and detail in the JSON or the verification evidence. Fix the cause, then `specter unblock <slug> --reason ...` and verify again. Do not edit evidence or state to clear it. |
| A test passes when it should be red | The test does not prove the missing behavior. Revise the test with the owner; a red that passes is not evidence. |
| A green run fails | The implementation is incomplete. Do not mark the task done and do not weaken the test. |
| A task cannot be marked done | It needs a passing test that finished after the task started. Run the test again after starting the task. |
| `verify-work-order` reports `red_green` | The execution layer must supply a genuine failing run before the passing run, for the same command and spec hash. Re-running the green command does not repair the history. |
| `verify-work-order` reports `test_integrity` | A test file changed after or between the runs. Restore the tested version, or produce fresh red and green evidence against the new test. |
| `verify-work-order` reports `spec_hash` | The approved artifacts no longer match the hash. A changed spec needs a new work order and a new owner approval; never edit the hash. |
| `verify-work-order` reports `security_privacy_hash` | The `SP-*` obligations changed after approval. Restore the approved block or create a new work order and owner approval; never edit the hash. |
| `grill finalize` says the review is missing or stale | Record `specter grill review` against the current spec and security hashes. A review of an earlier draft cannot approve a changed spec. |
| The ledger chain is broken | Stop, preserve the file, and investigate who or what wrote it. Do not append to a broken chain as if it were valid. |
| A secret pattern is reported | Treat it as a real incident. Remove the value, rotate if it was live, and record only the file and line in your report. |

When a finding is a genuine accepted risk, record the acceptance where the
contract keeps it: a grill answer (`q.risks` or `q.security_privacy`), the
brief's Risks section, or a review finding with a reason. Silence is not
acceptance.

## Operator checklist

Before handing off:

- `specter status <slug> --json` shows the expected stage and both approvals.
- The evidence directory has a red run and a later green run.
- `grill review` is recorded, matches both current hashes, and is PASS or has an
  explicit owner acceptance.
- `review.json` is valid and has no blockers; the reviewer summary names the
  tests it inspected.
- `specter verify <slug> --json` passes with fresh runs.
- `specter ledger verify --json` finds no chain problems.
- No secret pattern appears in artifacts, logs, or the work order.

For an approved work order, also:

- `specter work-order validate --path ... --json` passes.
- `specter verify-work-order ... --json` passes and writes
  `verification.json`.
- The verification ledger entry names the same failed-check set you saw.
