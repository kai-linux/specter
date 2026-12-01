# Specter architecture

Specter is the **public contract layer** for intent-driven software delivery. It turns a
structured conversation with an intent owner into an approved work order, hands that
order to an execution layer, and verifies the result. It does **not** dispatch agents,
own a queue, create worktrees, or merge code. The execution layer owns execution.

## Position in the stack

```text
Intent owner
   │  opencode: specter grill
   ▼
Approved work order (schema + spec bundle)
   │  specter handoff → tracker adapter (Jira / GitHub / file)
   ▼
Execution layer
   │  dispatcher → opencode runner → worktree
   ▼
Builder: failing test → implementation → green
   │  specter verify (headless)
   ▼
Review-ready PR + evidence (Bitbucket / GitHub)
```

The contract is deliberately one-way at the start and one feedback edge at the end:

- **Down:** a complete, approved work order that needs no further questions.
- **Up:** verification evidence and a reviewable result.

## Boundaries

| Concern | Specter | Execution layer |
|---|---|---|
| Intent-owner conversation | **Owns** | — |
| Requirements / acceptance criteria | **Owns** | Consumes |
| Design and task breakdown | **Owns** | Consumes |
| Work-order schema and validation | **Owns** | Consumes |
| Tracker handoff | **Owns via adapter** | May update status |
| Queue, dispatch, scheduling | — | **Owns** |
| Worktrees, branches, PRs | — | **Owns** |
| Agent runtime (`opencode`) | Defines the contract | **Owns** |
| TDD prompt and red/green contract | Defines the contract | **Enforces** |
| Post-run verification | **Owns the gate** | Invokes and enforces |
| Merge / release policy | — | **Owns** |

If a feature needs a queue, a scheduler, a worktree, or a merge, it belongs to the
execution layer. If it needs a question, a criterion, a hash, or a handoff, it belongs
to Specter.

## Core objects

| Object | Location | Purpose |
|---|---|---|
| Intent | Tracker / owner input | Raw request or ticket |
| Grill session | `.specter/grill/<session-id>/` | Questions, answers, open issues |
| Work order | `.specter/orders/<work-order-id>/work-order.json` | Approved, machine-readable contract |
| Spec bundle | `.specter/orders/<id>/brief.md`, `design.md`, `tasks.json` | Human-readable detail |
| Handoff record | `.specter/orders/<id>/handoff.json` | Tracker key, URL, timestamps |
| Verification evidence | `.specter/orders/<id>/verification.json` | Command results, hashes, gate outcome |

The work order and spec bundle are **committed to the repository**. The tracker item
contains a short summary and a pointer plus hash; it does not hold the full spec. This
avoids drift between Jira/Confluence/GitHub text and the version that is executed.

## Work-order lifecycle

```text
draft -> in-review -> approved -> handed-off -> verified
                                      │
                                      └-> failed / escalated
```

- `draft`: grill session is open; questions may be missing.
- `in-review`: the deterministic validator passes, but the owner has not approved.
- `approved`: the owner approved the spec hash and the security/privacy hash.
- `handed-off`: a tracker item exists and points to the work order.
- `verified`: the post-run gate passed.
- `failed` / `escalated`: the execution layer could not complete the contract.

The work order itself is immutable after approval. Any change to an approved artifact
requires new hashes and a new owner approval. The execution layer must refuse a
work order whose hash does not match the files.

## Adapter interfaces

Specter ships interfaces and small built-in adapters. It never bundles credentials.

### Tracker

```text
create_item(work_order) -> {key, url}
comment(work_item, body) -> None
get_status(work_item) -> status
```

Built-ins: `file` (for tests and offline use), `jira`, `github`. A Jira-based execution layer
uses Jira for work items and optionally Confluence for the spec page.
Bitbucket is a **code host**, not a tracker; branch and PR planning belongs to the
execution adapter.

### Code host

```text
branch_plan(work_order) -> {branch, base, title, description}
```

Built-ins: `bitbucket`, `github`, `local`. Specter does not create branches or PRs in
v1; it provides the naming and description contract the execution layer uses.

### Runner / execution adapter

```text
prompt(work_order) -> text
command(work_order) -> argv
result_schema(work_order) -> schema
```

Built-ins: `agent-os`, `opencode`, `local`. `agent-os` is a contract name, not a
Python import. The execution layer calls Specter via its CLI or a stable JSON output;
it must not import private internals.

### Verifier

```text
verify(work_order, repo, evidence_out) -> {exit_code, evidence}
```

The verifier is the only part of Specter that runs a process. It runs the approved
test commands, checks red/green evidence, maps acceptance criteria to tests, and writes
`verification.json`. It fails closed.

## Source of truth

1. `work-order.json` is authoritative.
2. `brief.md`, `design.md`, `tasks.json`, and the test plan are hashed into
   `approval.spec_hash`.
3. The tracker item carries:

```specter-work-order
{"id":"wo-...","path":".specter/orders/wo-.../work-order.json","sha256":"sha256:..."}
```

4. The execution layer loads the path, verifies the hash, and refuses to run on a
   mismatch.
5. Status transitions in the tracker are operational; they do not replace the work
   order.

The fenced block is plain text and survives Jira, Confluence, GitHub, and Markdown
copies. Do not rely on HTML comments, which trackers may sanitize.

## Atlassian mapping

| Specter concept | Atlassian destination |
|---|---|
| Work order | Jira issue (Task/Story) + `.specter/orders/<id>/work-order.json` in the repo |
| Spec bundle | Confluence page in the configured space, linked from Jira |
| Handoff marker | Fenced block in the Jira description |
| Branch plan | Bitbucket branch name and PR title/description |
| Verification evidence | Jira comment and/or repository artifact; never a secret |
| Status | Jira workflow transition, owned by the execution layer |

The Jira project key, issue type, labels, components, Confluence space, and page title
are fields in `handoff`, not hardcoded constants. The GitHub adapter exists for the
older execution layer and for public examples.

## Opencode integration

Opencode is the interactive surface for the intent owner:

- Skills under `.opencode/skills/*/SKILL.md` drive `specter grill`, `specter compile`,
  `specter handoff`, and `specter verify`.
- Agents under `.opencode/agents/*.md` define the planner, builder, independent
  reviewer, and adversarial grill reviewer. Templates under
  `.opencode/templates/specter/` provide starting structures for the brief,
  design, and task artifacts.
- The CLI is deterministic; Opencode owns the conversation.
- The execution layer invokes `opencode run` in non-interactive mode. The exact flags
  are configuration, not assumptions; verify them with `opencode run --help` on the
  target version.

## Security model

- No secrets in the repository, work orders, tracker descriptions, Confluence pages, or
  evidence files. Adapters read credentials from environment variables or a secret
  manager.
- The CLI does not call the network except in explicitly selected tracker adapters.
- The verifier runs user-approved argv lists, never a shell; it applies timeouts,
  output limits, and secret redaction.
- A public work order may contain owner names and repository URLs; never tokens,
  customer data, or internal hostnames.
- A failed hash, missing approval, or missing test evidence is a hard failure, not a
  warning.

## Public / private split

| Repository | Visibility | Responsibility |
|---|---|---|
| `specter` | Public | Schemas, grill, compiler, adapters, verifier, docs |
| Execution layer | Private or public | Queue, dispatch, worktrees, tracker/code-host operations, PR/merge |

Specter must remain useful without a particular execution layer. The execution
layer depends on Specter's published contract, not the reverse.
