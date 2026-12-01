# Grill: the intent-owner session

`specter grill` is a structured requirements-engineering conversation between an
intent owner and an Opencode agent. The CLI does not talk to a model. It stores the
session, returns the next question, validates completeness, and freezes the approved
work order.

## Goals

- Turn a vague intent into an observable, testable contract.
- Surface ambiguity, hidden dependencies, and non-goals **before** the night run.
- Reach an explicit owner approval with a spec hash.
- Produce a work order that needs no further questions during execution.

## Non-goals

- No solution design by the intent owner; the design is a separate artifact.
- No automatic approval.
- No code, branches, or PRs.
- No model calls from the CLI.

## Session protocol

```text
specter grill start --intent "..." --owner "..." [--source-ref ...]
specter grill next --session <id> --json
specter grill record --session <id> --question <qid> --answer "..."
specter grill record --session <id> --question <qid> --open --answer "why it is open"
specter grill check --session <id> [--json]
specter grill finalize --session <id> --by <owner> --confirm-hash <sha256:...>
```

The Opencode skill loops:

1. `grill next` returns the next unanswered question.
2. The agent asks it, one question at a time, and follows up when the answer is vague.
3. `grill record` stores the answer; `--open` marks a question the owner cannot answer yet.
4. `grill check` returns all missing or weak areas plus the current `spec_hash`.
5. The agent resolves them, shows the owner the hash, and records the owner's
   approval answer (it must contain that exact hash).
6. `grill finalize --confirm-hash <sha256:...>` imports the same hash and writes the
   work order. A different hash or a wrong approver is rejected.

A session that is not `ready` cannot be finalized. A session that is not approved
cannot be handed off.

## Fixed question tree

The tree is fixed in code (`src/specter/grill.py`) and docs. The agent may ask
follow-ups, but it may not skip a required question.

### 1. Problem and people

| ID | Question | Required |
|---|---|---|
| `q.problem` | What problem are we solving, in one paragraph? | yes |
| `q.users` | Who is affected, and what do they do today? | yes |
| `q.why_now` | Why now, and what happens if we do nothing? | yes |

### 2. Outcome

| ID | Question | Required |
|---|---|---|
| `q.outcome` | What observable outcome proves this worked? | yes |
| `q.success_metric` | What metric, event, or user-visible behavior will show success? | yes |

### 3. Scope

| ID | Question | Required |
|---|---|---|
| `q.in_scope` | What is in scope for this work order? | yes |
| `q.non_goals` | What is explicitly out of scope? At least one. | yes |
| `q.dependencies` | What must exist or be true before this can start? | yes |

### 4. Constraints

| ID | Question | Required |
|---|---|---|
| `q.constraints` | Technical, policy, time, or compatibility constraints? | yes |
| `q.nfr` | Any performance, security, privacy, accessibility, or operability limits? | yes |

### 5. Acceptance criteria

Ask for **3–7** criteria. Each must be observable and have a verification.

| ID | Question | Required |
|---|---|---|
| `q.acceptance` | Give each criterion in EARS or Given/When/Then form. | yes |
| `q.acceptance_verification` | For each criterion, name the test or command that proves it. | yes |

Reject criteria that are not observable: "better", "clean", "robust", "user-friendly",
"works", "as discussed". Ask for the observable behavior.

### 6. Test plan

| ID | Question | Required |
|---|---|---|
| `q.test_commands` | What exact test command(s) run in the repository? | yes |
| `q.red_green` | Which test should fail before the change and pass after? | yes |
| `q.fixtures` | What fixtures, seeds, or environment does the test need? | no |

### 7. Risks

| ID | Question | Required |
|---|---|---|
| `q.risks` | What could go wrong, and how do we mitigate it? | yes |
| `q.security_privacy` | Any security, privacy, secrets, or data-handling concerns? | yes |
| `q.rollback` | How do we undo or disable the change? | yes |

### 8. Handoff

| ID | Question | Required |
|---|---|---|
| `q.repository` | Repository URL, project/slug, and base branch? | yes |
| `q.tracker` | Jira project/key, issue type, labels, or GitHub/file equivalent? | yes |
| `q.code_host` | Bitbucket/GitHub/local, branch pattern, PR target? | yes |
| `q.owner` | Who owns the intent and approves the spec? | yes |

### 9. Approval

| ID | Question | Required |
|---|---|---|
| `q.approval` | Does the owner approve this exact spec hash? | yes |

## Deterministic validation

`grill check` returns a list of findings. It fails closed.

Required:

- every required question has an answer of at least the configured minimum length;
- at least one non-goal, one constraint, and one dependency;
- 3–7 acceptance criteria;
- each criterion has a non-empty verification reference;
- every criterion appears in the test plan's `acceptance_map`;
- test commands are argv arrays, never shell strings;
- no `TBD`, `TODO`, `<placeholder>`, `???`, or "as discussed";
- no secret pattern in any answer;
- owner name, repository, base branch, and tracker destination are present;
- no open questions remain;
- the approval hash matches the canonical spec.

Weak-answer heuristics (warnings, not failures):

- answer is shorter than 20 characters;
- acceptance criterion contains only subjective adjectives;
- test command has no assertion or test path;
- risk has no mitigation;
- no rollback.

## Devil's-advocate prompts

The agent must challenge, not just transcribe:

- "What is the smallest observable behavior that proves this?"
- "What would make this criterion pass without actually solving the problem?"
- "Which existing behavior could this break?"
- "What happens on empty, duplicate, slow, or unauthorized input?"
- "Which dependency is not in this repository?"
- "What should the agent do if the spec is ambiguous at night? It must escalate, not
  guess."

If the owner cannot answer, record an open question. A session with open questions
cannot be finalized.

## Answers and approvals

Session file: `.specter/grill/<session-id>/session.json`

```json
{
  "schema_version": 1,
  "session_id": "grill-20261201-refunds",
  "intent": "Refunds within 14 days",
  "owner": {"name": "Kai", "team": "Delivery"},
  "status": "open",
  "answers": {
    "q.problem": "...",
    "q.non_goals": ["No partial refunds", "No multi-currency"]
  },
  "acceptance_criteria": [
    {
      "id": "AC-1",
      "statement": "WHEN ... THE system SHALL ...",
      "format": "ears",
      "verification": {"kind": "test", "ref": "tests/test_refunds.py::test_window"}
    }
  ],
  "open_questions": [],
  "approval": null
}
```

Finalization writes:

- `.specter/orders/<work-order-id>/work-order.json`
- `.specter/orders/<work-order-id>/brief.md`
- `.specter/orders/<work-order-id>/design.md`
- `.specter/orders/<work-order-id>/tasks.json`
- `.specter/orders/<work-order-id>/approval.json`

The approval line must be typed by the owner, not generated by the agent:

```text
approve <session-id> <sha256:...>
```

## Opencode skill

`plugin/skills/specter-grill/SKILL.md` drives the loop. It must:

- ask exactly one question at a time;
- use `specter grill next --json` rather than guessing the next question;
- challenge vague answers;
- never approve on the owner's behalf;
- stop when `grill check` is clean and the owner approves;
- never write code or create a tracker item during the grill.

The skill is the conversation; the CLI is the state machine.
