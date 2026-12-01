# Grill: the intent-owner session

`specter grill` is a structured requirements-engineering conversation between an
intent owner and an Opencode agent. The CLI does not talk to a model. It stores the
session, returns the next question, validates completeness, and freezes the approved
work order.

## Goals

- Turn a vague intent into an observable, testable contract.
- Surface ambiguity, hidden dependencies, and non-goals **before** the night run.
- Reach an explicit owner approval with a spec hash and a security/privacy hash.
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
specter grill review --session <id> --overall PASS|FAIL|INCONCLUSIVE \
  [--findings-file findings.json] [--accepted-by <owner> --accepted-reason "..."]
specter grill finalize --session <id> --by <owner> \
  --confirm-hash <sha256:...> --confirm-security-hash <sha256:...>
```

The Opencode skill loops:

1. `grill next` returns the next unanswered question.
2. The agent asks it, one question at a time, and follows up when the answer is vague.
3. `grill record` stores the answer; `--open` marks a question the owner cannot answer yet.
4. `grill check` returns all missing or weak areas plus the current `spec_hash`
   and `security_privacy_hash`.
5. Once every answer except `q.approval` is settled, the agent dispatches the
   reviewer and records the result with `grill review`. The review is bound to
   both current hashes.
6. The agent shows the owner both hashes and records the approval answer; it
   must contain both exact hashes.
7. `grill finalize --confirm-hash ... --confirm-security-hash ...` imports the
   same hashes and writes the work order. A different hash, a wrong approver, a
   missing review, or a stale review is rejected.

A session that is not `ready` cannot be finalized. A session without a current
recorded review cannot be finalized. A session that is not approved cannot be
handed off.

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
| `q.approval` | Does the owner approve these exact spec and security/privacy hashes? | yes |

## Coverage categories

The fixed tree guarantees that every required topic is asked. The coverage pass
prevents a technically complete session from being shallow. After the tree is
answered, scan the recorded answers against these categories and ask a
follow-up only for a partial, missing, or ambiguous one:

| Category | Covered by | Ask when |
|---|---|---|
| Functional scope | `q.problem`, `q.users`, `q.outcome`, `q.in_scope`, `q.non_goals` | A role, happy path, or failure path is unstated |
| Domain and data | `q.outcome`, `q.constraints`, `q.acceptance` | Entities, identity, uniqueness, lifecycle, or volume are unclear |
| Interaction and UX | `q.users`, `q.outcome`, `q.acceptance` | Empty, error, loading, accessibility, or localization behavior is missing |
| Non-functional quality | `q.nfr` | A performance, availability, or scale claim has no measurable threshold |
| Security and privacy | `q.security_privacy`, `q.nfr` | Access rules, personal/sensitive data, consent, audit, or retention are unaddressed |
| Integration and dependencies | `q.dependencies`, `q.repository`, `q.code_host` | An external service, import/export, or dependency failure behavior is missing |
| Edge cases | `q.acceptance`, `q.risks` | Empty, invalid, duplicate, slow, concurrent, partial-success, or unauthorized input is missing |
| Undo and recovery | `q.rollback`, `q.risks` | Mistake recovery, bulk actions, or notifications are part of the outcome and unstated |
| Constraints and tradeoffs | `q.constraints`, `q.non_goals` | A business constraint, rejected alternative, or tradeoff is unstated |
| Terminology | all answers | A vague word ("fast", "robust", "clean") is not quantified |
| Completion signals | `q.acceptance`, `q.acceptance_verification`, `q.success_metric` | A criterion is not observable or has no check |

Do not spend a follow-up on a category the project rules, an earlier answer, or
an explicit non-goal already settles. A follow-up that needs a technical
decision is out of scope and belongs to planning.

### Question discipline

The fixed tree is mandatory and does not count toward the follow-up budget.
The skill may ask at most 5 follow-ups per round (one pass over the open
frontier) and 10 per session. Each question gets a recommended answer. When
the budget is exhausted and a critical gap remains, the session cannot be
finalized until the owner supplies the missing fact or records an accepted
risk in the relevant answer.

The CLI does not enforce the follow-up budget; it is skill discipline. The CLI
does enforce the required tree, answer length, acceptance-criteria count,
verification mapping, open questions, and the approval hash.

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
- the approval contains the exact spec hash and security/privacy hash.

Weak-answer heuristics (warnings, not failures):

- answer is shorter than 20 characters;
- acceptance criterion contains only subjective adjectives;
- test command has no assertion or test path;
- risk has no mitigation;
- no rollback.

## Adversarial review

A complete answer set proves that the recorded answers are structurally
complete; it does not prove that the requirement is coherent. Once every answer
except `q.approval` is settled, the skill dispatches the read-only
`specter-grill-reviewer` subagent over the session file, the repository context,
and the owner's intent. The reviewer applies seven lenses:

| Lens | Critical when |
|---|---|
| Gap | A core behavior, role, data path, or failure path is missing |
| Contradiction | A conflict changes implementation or acceptance |
| Acceptance criteria | A core criterion cannot be judged true or false |
| Feasibility | Scope depends on evidence that cannot be obtained |
| Security and privacy | Sensitive data, access control, or a required privacy review is unaddressed |
| Testability | A core criterion needs manual-only or unavailable verification |
| Codebase | The requirement assumes behavior the repository does not have |

It returns `Overall: PASS|FAIL|INCONCLUSIVE` plus lens-tagged findings and a
suggested fix. The parent records the result with:

```bash
specter grill review --session <id> --overall PASS --findings-file findings.json
```

`--findings-file` is a JSON array of the reviewer's findings; the CLI stores it
with a `findings_hash`. A non-PASS review requires `--accepted-by` and
`--accepted-reason`; the owner may instead resolve the finding and re-run the
review. A finding is never silently dropped.

The review is bound to the current `spec_hash` and `security_privacy_hash`. If
the spec or the `security_privacy` obligations change after the review,
finalization fails as stale and the reviewer must run again. `grill finalize`
refuses a session with no recorded review, a non-PASS review without owner
acceptance, or a stale review. A `grill.reviewed` event is appended to the audit
ledger.

The agent must challenge, not just transcribe:

- "What is the smallest observable behavior that proves this?"
- "What would make this criterion pass without actually solving the problem?"
- "Which existing behavior could this break?"
- "What happens on empty, duplicate, slow, or unauthorized input?"
- "Which dependency is not in this repository?"
- "Who may read or change this data, and what happens on unauthorized access?"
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
  "review": {
    "reviewer": "specter-grill-reviewer",
    "at": "2026-12-01T10:20:00Z",
    "overall": "PASS",
    "findings": [],
    "findings_hash": "sha256:...",
    "spec_hash": "sha256:...",
    "security_privacy_hash": "sha256:...",
    "accepted_by": null,
    "accepted_reason": null
  },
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
approve <session-id> <spec-sha256:...> <security-privacy-sha256:...>
```

## Opencode skill

`plugin/skills/specter-grill/SKILL.md` drives the loop. It must:

- ask exactly one question at a time;
- use `specter grill next --json` rather than guessing the next question;
- apply the coverage pass and stay within the follow-up budget;
- challenge vague answers;
- dispatch `specter-grill-reviewer` once every answer except `q.approval` is
  settled, and record the result with `specter grill review`;
- never approve on the owner's behalf;
- stop when the review is recorded, the owner approves both hashes, and
  `grill finalize` writes the order;
- never write code or create a tracker item during the grill.

The skill is the conversation; the CLI is the state machine.
