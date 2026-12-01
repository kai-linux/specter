# Work order contract

A **work order** is the approved, machine-readable contract between an intent owner
and an execution layer. It is the source of truth for what to build, how to verify it,
and where it is handed off.

- Schema: [`schemas/work-order.schema.json`](../schemas/work-order.schema.json)
- Location: `.specter/orders/<work-order-id>/work-order.json`
- Status: never edited after approval; a change creates a new hash and a new approval.

## Why a file plus a tracker item

A tracker description is a poor database: formatting, sanitization, and edits make it
unreliable. The work order lives in the repository, where it is diffable, hashed, and
available in the execution worktree. The tracker item carries only a short summary and
a pointer:

````text
```specter-work-order
{"id":"wo-20261201-refunds","path":".specter/orders/wo-20261201-refunds/work-order.json","sha256":"sha256:..."}
```
````

The execution layer loads the path from the checked-out branch, verifies the hash, and
refuses to run on a mismatch.

## Lifecycle

| Phase | Meaning | Gate |
|---|---|---|
| `draft` | Grill session is open | — |
| `in-review` | Deterministic validation passes | `specter grill check` |
| `approved` | Owner approved the spec and security/privacy hashes | `specter grill finalize` |
| `handed-off` | A tracker item points to the work order | `specter handoff` |
| `verified` | Post-run verification passes | `specter verify-work-order` |
| `failed` / `escalated` | Execution could not satisfy the contract | execution layer |

## Required fields

| Field | Purpose |
|---|---|
| `schema_version` | Contract version (`1`) |
| `work_order_id` | Stable ID, `wo-...` |
| `created_at` | ISO 8601 UTC |
| `owner` | Intent owner name, optional team/handle |
| `repository` | Provider, URL, project, slug, base branch |
| `goal` | One paragraph, outcome-oriented |
| `non_goals` | Explicit exclusions; at least one |
| `constraints` | Technical, policy, or delivery constraints |
| `acceptance_criteria` | Observable criteria, each with a verification reference |
| `test_plan` | Commands, red/green requirement, AC-to-test map |
| `risks` | Product/technical risks and mitigations |
| `security_privacy` | Security/privacy concerns and mitigations |
| `handoff` | Tracker and code-host destination |
| `execution` | Adapter, runner, model, timeout, worktree requirement |
| `approval` | Owner, timestamp, spec hash, security/privacy hash |
| `artifacts` | Paths to brief, design, tasks, optional test plan/bundle |

Optional: `source`, `updated_at`, `extensions`.

## Spec hash

`approval.spec_hash` covers the approved specification, not the mutable tracker text.
Compute it over a canonical object:

```json
{
  "acceptance_criteria": [...],
  "artifacts": {"brief": "...", "design": "...", "tasks": "..."},
  "goal": "...",
  "non_goals": [...],
  "test_plan": {...}
}
```

Serialization: UTF-8, sorted keys, compact separators, LF. Hash: SHA-256, written as
`sha256:<64 lowercase hex>`. Any change to an approved artifact invalidates the hash.

## Security/privacy hash

`approval.security_privacy_hash` is a second SHA-256 over the canonical
`security_privacy` block:

```json
{"security_privacy": [ ... ]}
```

It uses the same canonical serialization as the spec hash: UTF-8, sorted keys,
compact separators, LF, written as `sha256:<64 lowercase hex>`. The owner
approves it explicitly alongside `spec_hash`, and
`specter verify-work-order` recomputes it and fails on a mismatch. This keeps
the v1 spec-hash definition stable while making the `SP-*` obligations
tamper-evident.

## Acceptance criteria

Use EARS or Given/When/Then. Each criterion needs a verification:

- `test`: a test path or test ID that fails before the change and passes after.
- `command`: an argv command with an observable exit code.
- `manual`: an explicitly approved manual check; use sparingly.

Example:

```json
{
  "id": "AC-1",
  "statement": "WHEN a cart total is calculated, THE service SHALL apply a 10% discount for orders above 100 EUR.",
  "format": "ears",
  "priority": "must",
  "verification": {"kind": "test", "ref": "tests/test_price.py::test_discount"}
}
```

## Security and privacy

`security_privacy` is a required array of `SP-*` items. Each item names one
concrete concern and the mitigation the implementation or evidence must show:

```json
{
  "id": "SP-1",
  "concern": "Refund endpoints expose another tenant's orders when an id is guessed.",
  "mitigation": "Authorize every read and write by tenant and order ownership; cover the denial path with a test.",
  "severity": "high"
}
```

Write one item for each applicable concern, not a generic checklist:

- personal, sensitive, or regulated data the change reads, writes, exports, or logs;
- authentication and authorization, including object-level and tenant-level
  ownership, not only route-level login;
- secrets, tokens, keys, and credentials, named by environment variable only;
- untrusted input that reaches a query, shell, template, file path,
  deserializer, or outbound request;
- audit logging, retention, deletion, consent, and cross-tenant access;
- security-relevant defaults, dependency additions, and failure behavior.

An empty array is valid only when none of those apply; say why in `goal` or
`constraints`. Do not put a secret, personal data, or a real hostname in an
item. The independent reviewer treats an unaddressed high-severity item as a
blocker and an unaddressed medium or low item as major.

## Test plan and TDD

`test_plan.commands` is an argv list. No shell, no string splitting.

```json
{
  "id": "cmd-test",
  "argv": ["python", "-m", "pytest", "-q"],
  "timeout_seconds": 600
}
```

When `red_green_required` is `true`, the execution layer must record:

1. a failing run against the new or changed test before implementation;
2. a passing run after implementation;
3. both runs at the same spec hash.

The verifier checks the evidence; it cannot prove intent. A missing red run is a
failure, not a warning.

`acceptance_map` ties every criterion to at least one command and, where applicable,
test paths:

```json
{
  "criterion": "AC-1",
  "commands": ["cmd-test"],
  "test_paths": ["tests/test_price.py"]
}
```

## Handoff

The tracker is selected by field, not by code path:

```json
{
  "tracker": "jira",
  "project_key": "PROJ",
  "issue_type": "Task",
  "labels": ["agent-os", "specter"],
  "components": ["delivery"],
  "confluence_space": "ENG",
  "page_title": "Specter spec: refunds",
  "code_host": "bitbucket",
  "branch_pattern": "feature/{work_order_id}",
  "pr_target": "main"
}
```

Supported values: `jira`, `github`, `file`; code host `bitbucket`, `github`, `local`.
The GitHub adapter is kept for the older execution layer and public examples.

## Execution

```json
{
  "adapter": "agent-os",
  "runner": "opencode",
  "agent": "builder",
  "model": "provider/model",
  "timeout_seconds": 3600,
  "worktree_required": true
}
```

`adapter` names the execution layer; `runner` names the executable harness. The
execution layer may override model/agent from its own policy, but it must not change
the spec, acceptance criteria, or test plan.

## CLI validation

```bash
specter work-order validate --path .specter/orders/wo-.../work-order.json --json
```

The command exits `0` for a valid document, `1` for findings, and `2` for a
missing or unreadable file. With `--json` it prints a stable, sorted array of
`{code, path, message}` findings. Structural validation checks the *format* of
`approval.spec_hash`; the artifact-content check is performed by the verifier
(`verify_work_order_hash`) against a checked-out repository. The checked-in
example therefore validates before its artifact files are materialized.

## Verification gate

The post-run gate is separate from structural validation:

```bash
specter verify-work-order --work-order .specter/orders/<id>/work-order.json \
  --repo . --evidence red-green.json --evidence-out verification.json
```

It fails closed when any of these is false:

1. the work order is structurally valid; `approval.spec_hash` matches the
   artifact contents in `--repo`; and `approval.security_privacy_hash` matches
   the current `security_privacy` block;
2. every approved command runs fresh, argv-only, within its timeout and matches
   its `expect` value;
3. red/green evidence exists for the TDD command(s): a failing run before a
   passing run, for the same `command_id` and spec hash;
4. every test path in `acceptance_map` still has the hash captured by the green
   run (a changed test file fails the gate);
5. no secret pattern appears in artifacts, command output, or evidence logs;
6. every acceptance criterion is mapped to a command.

The evidence file is produced by the execution layer:

```json
{
  "schema_version": 1,
  "work_order_id": "wo-20261201-refunds",
  "spec_hash": "sha256:...",
  "runs": [
    {
      "id": "red-1",
      "command_id": "cmd-test",
      "result": "fail",
      "started_at": "2026-12-01T10:00:00Z",
      "finished_at": "2026-12-01T10:01:00Z",
      "test_files": {"tests/test_refunds.py": "sha256:..."},
      "log": "optional, scanned for secrets"
    }
  ]
}
```

`verification.json` records the gate result, every command's exit code, duration,
output hashes, and the red/green evidence metadata. Raw evidence logs are not
copied into it, so a rejected log cannot leak a secret into the verification
record.

Exit codes: `0` verified, `1` gate failure, `2` usage/config, `3` internal.

## Audit ledger

Approval, handoff, and verification append hash-chained entries to
`.specter/ledger.jsonl`:

| Event | Written by | Payload |
|---|---|---|
| `work_order.approved` | `grill finalize` or `compile` | work-order id, spec hash, security/privacy hash, approver, source |
| `work_order.handed_off` | `handoff` | tracker, item key/URL, dry-run flag |
| `work_order.verification` | `verify-work-order` | gate result and failed check IDs |

```bash
specter ledger verify --json
```

Each entry commits to the previous entry's hash. The ledger does not contain
spec bodies, credentials, or raw command output. A broken chain, missing
approval, or mismatch between the ledger and the order hash is a failure.

## Validation rules

A work order is valid only when:

- all required fields are present and typed correctly;
- `work_order_id` matches the containing `.specter/orders/<id>/`
  directory when the document is stored there;
- at least one non-goal, one constraint, and one acceptance criterion exist;
- every acceptance criterion has a verification;
- every criterion appears in `acceptance_map`;
- every command ID referenced by `acceptance_map` exists;
- `red_green_required` is a boolean;
- `spec_hash` and `security_privacy_hash` are well-formed; the verifier
  additionally checks that both match the current contents;
- no secret pattern is present;
- the owner approval exists and is not older than `created_at`; the verifier
  may additionally compare artifact freshness.

The CLI must print machine-readable findings with `--json` and exit `1` on a failed
check, `2` on usage/config errors.

## Example

See [`docs/examples/work-order.json`](examples/work-order.json) for a complete example.

## See also

- [Evidence, hashes, and the ledger](evidence.md) — what the gate records,
  how to read a failed check, and how to recover without rewriting evidence.
