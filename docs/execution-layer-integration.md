# Execution-layer integration contract

Specter is a standalone contract layer. An execution layer — a dispatcher, an
agent runner, and the tracker/code-host writes — consumes Specter through stable
CLI commands and JSON. It must not import Specter internals.

This document describes the integration surface, not any particular execution
implementation. Tracker and code-host names below are examples; the contract is
the same for other providers.

## Contract surface

```text
specter work-order validate --path <file> --json
specter handoff --work-order <file> --repo <path> [--tracker jira|github|file] [--execute] --json
specter verify-work-order --work-order <file> --repo <path> \
  [--evidence <file>] --evidence-out <file> --json
specter grill start|next|record|check|finalize ...
specter compile --feature <slug> ...
```

`grill` and `compile` are producer-side commands. An execution layer normally
only needs `work-order validate`, `handoff`, and `verify-work-order`.

Exit codes:

- `0`: success
- `1`: contract or verification failure
- `2`: usage/configuration error
- `3`: unexpected internal error

`handoff` is a dry run unless `--execute` is passed. Dry-run mode prints the
request payload and creates no tracker item.

## 1. Intake: preserve the work order

When a tracker item contains a Specter pointer, the execution layer must not
re-infer acceptance criteria. The pointer is a fenced block:

````text
```specter-work-order
{"id":"wo-20261201-refunds","path":".specter/orders/wo-20261201-refunds/work-order.json","sha256":"sha256:..."}
```
````

Formatter behaviour:

```text
if body contains a specter-work-order block:
    parse JSON
    require id, path, sha256
    pass the pointer through to the prompt builder
    do not call the LLM task formatter
else:
    keep the existing formatter behaviour
```

The prompt builder loads the work order from the checked-out worktree, verifies
the hash, and passes the full JSON plus the spec files to the agent. If the file
is missing, the hash does not match, or the work order is not approved, the task
is blocked as a contract failure. Do not fall back to the raw issue text.

The tracker item is a pointer and a human summary, not the source of truth. It
is editable and may be sanitized; the work order is diffable, hashed, and
present in the worktree.

## 2. Agent runner

Add a runner branch without changing the existing runner contract. The example
below uses an `opencode`-style runner; adapt the flags to the installed version
and treat them as configuration, not assumptions.

```bash
OPENCODE_BIN="${OPENCODE_BIN:-opencode}"
OPENCODE_MODEL="${OPENCODE_MODEL:-}"
OPENCODE_AGENT="${OPENCODE_AGENT:-builder}"

# Verify these flags with: opencode run --help
args=(run --file "$PROMPT" "Execute the attached Specter work order.")
[ -n "$OPENCODE_MODEL" ] && args+=(--model "$OPENCODE_MODEL")
[ -n "$OPENCODE_AGENT" ] && args+=(--agent "$OPENCODE_AGENT")
"$OPENCODE_BIN" "${args[@]}"
```

Requirements:

- The exact flags are configuration; verify them with the installed runner.
- The prompt file is passed as a file, not as an unquoted shell string.
- The process runs in the existing worktree and inherits the task timeout.
- A missing runner binary is a runner/configuration failure, not a task failure;
  use the execution layer's existing classification.
- Do not add approval bypasses; the execution layer owns its sandbox policy.

## 3. Builder prompt: TDD is part of the contract

The prompt must include the work order, the acceptance criteria, the test
commands, and these rules:

```text
You are executing an approved Specter work order. Do not change the acceptance
criteria, scope, or test plan. Do not ask questions; if the work order is
ambiguous, write an escalated result file and stop.

1. Read the work order and the spec bundle from the worktree. Verify the spec
   hash and the security/privacy hash.
2. Run the red test command before changing implementation code. Record the command,
   exit code, and output.
3. Implement only the approved scope. Do not weaken, skip, or delete tests.
4. Run the green test command. Record the command, exit code, and output.
5. Run the configured lint/verify commands.
6. Address every `security_privacy` (`SP-*`) item, or escalate if a mitigation
   is not implementable within the approved scope.
7. Write the result file with the TDD evidence, the acceptance-criteria
   mapping, and a note for each `SP-*` item.
```

The execution layer must reject a result that lacks a red run, a green run, a
mapping for every acceptance criterion, or an unaddressed high-severity
`SP-*` item. The agent's own prose is not evidence.

## 4. Post-run gate

After the agent exits and before a change is considered review-ready, run:

```bash
specter verify-work-order \
  --work-order .specter/orders/<id>/work-order.json \
  --repo . \
  --evidence <red-green.json> \
  --evidence-out verification.json
```

The verifier must:

- verify the spec hash and the security/privacy hash;
- run every approved command fresh, argv-only, with a timeout;
- check the red/green evidence and timestamps;
- check that every acceptance criterion maps to a command or test;
- check that no test file was weakened or deleted without approval;
- check for secret patterns in artifacts and logs;
- write machine-readable evidence.

If it fails, the execution layer blocks the task and escalates with the
evidence. It must not merge or mark the task complete.

## 5. Tracker and code-host mapping

| Step | Owner | Notes |
|---|---|---|
| Create the tracker item | Specter `handoff` | Description contains summary + pointer block |
| Create/update the spec page | Specter `handoff --confluence` | Spec bundle linked from the tracker item |
| Transition tracker status | Execution layer | Operational state, not the spec |
| Create the branch | Execution layer | Use `handoff.branch_pattern` |
| Open the pull request | Execution layer | Link the tracker key and Specter evidence |
| Comment verification | Execution layer | Attach evidence summary; no secrets |
| Merge | Execution layer policy | Specter has no merge authority |

Specter's built-in tracker adapters are `jira`, `github`, and `file`; code hosts
are `bitbucket`, `github`, and `local`. An execution layer may use different
providers as long as the work order and verification contract is unchanged.

Credentials are environment variables only. Specter's Jira and Confluence
adapters read:

```text
JIRA_BASE_URL
JIRA_EMAIL
JIRA_API_TOKEN
CONFLUENCE_BASE_URL
CONFLUENCE_EMAIL
CONFLUENCE_API_TOKEN
CONFLUENCE_SPACE
```

Never write values into the work order, tracker text, logs, or evidence.

## 6. Result contract

The runner result file (for example `.agent_result.md`) should carry the TDD and
acceptance evidence without breaking the execution layer's existing fields:

```markdown
## TDD
- Red: `python -m pytest -q` exit 1 at 2026-12-01T22:10:00Z
- Green: `python -m pytest -q` exit 0 at 2026-12-01T22:34:00Z
- Evidence: .specter/orders/wo-.../verification.json

## Acceptance
- AC-1: tests/test_refunds.py::test_window
- AC-2: tests/test_refunds.py::test_partial_rejected
```

Existing fields (`done`, `blockers`, `next_step`, `files_changed`, etc.) stay as
they are. The execution layer may add a `contract_failure` blocker code for a
missing or invalid work order.

## 7. Failure modes

| Condition | Action |
|---|---|
| Marker missing | Existing formatter path (unstructured issue) |
| Marker present, JSON invalid | Block: contract failure |
| Work order path missing | Block: contract failure |
| Hash mismatch | Block: contract failure |
| Work order not approved | Block: contract failure |
| Red evidence missing | Block: TDD failure |
| Green run fails | Block: test failure |
| Acceptance mapping missing | Block: contract failure |
| Verifier unavailable | Block: infrastructure failure |
| Ambiguous spec at night | Escalate with a question; do not guess |

## 8. Integration tests

- Marker detection accepts a valid block and rejects malformed JSON.
- Hash mismatch and missing file block before the agent starts.
- The runner builds the expected argv and fails cleanly when the binary is absent.
- The builder prompt contains every AC, every command, and the red/green rules.
- The post-run gate fails on red-only, green-only, missing mapping, and secret leaks.
- Tracker adapters create a dry-run item without network; live tracker tests are
  opt-in and use fake credentials.
- No test requires a live tracker or code-host instance in CI.

## 9. Compatibility

The contract is provider-neutral. An execution layer using a different tracker,
code host, or runner keeps the same work-order file, pointer block, and
verification gate. Fields such as `tracker`, `code_host`, and `runner` select
behaviour; they are data, not code paths, and may be overridden by the execution
layer's policy without changing the spec.
