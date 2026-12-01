---
name: specter-grill
description: Requirements interview with the intent owner, producing an approved Specter work order. Use before compile or handoff.
---

# Specter Grill

## Purpose

Turn a loose intent into an approved, testable work order. Interview the intent
owner, challenge vague answers, run an adversarial review, and stop only when
the frontier of decisions is empty and the owner approves both exact hashes.

The interview method is adapted from Matt Pocock's `grilling` skill (MIT). The
original license is retained in `plugin/licenses/mattpocock-skills-MIT.txt` and
`plugin/THIRD_PARTY_NOTICES.md`. This adaptation adds Specter's deterministic
session, coverage discipline, adversarial review, acceptance-criteria
validation, and owner approval hash.

## Required inputs

- The owner's intent, in their own words.
- The owner's name and team.
- The target repository, provider, and base branch.
- The tracker destination: Jira project/key, GitHub, or file.
- The code host: Bitbucket, GitHub, or local.
- Any known constraints, deadlines, or non-goals.

If the owner cannot provide the repository or tracker, stop and ask. Do not
invent a destination.

## Exact CLI calls

Use the `specter` CLI. Do not simulate its output.

```bash
specter grill start --intent "<intent>" --owner "<owner>" --json
specter grill next --session <session-id> --json
specter grill record --session <session-id> --question <qid> --answer "<answer>"
specter grill check --session <session-id> --json
specter grill review --session <session-id> --overall PASS|FAIL|INCONCLUSIVE \
  --findings-file <findings.json> [--accepted-by "<owner>" --accepted-reason "..."]
specter grill finalize --session <session-id> --by "<owner>" \
  --confirm-hash "<sha256:...>" --confirm-security-hash "<sha256:...>"
```

If `specter grill` is unavailable in this build, stop and report that the grill
CLI is not implemented. Do not fabricate a session, hash, or approval.

## Interview

Ask exactly one question at a time, using `grill next` rather than guessing.
Give a recommended answer for every question and follow up when the answer is
vague. Do not accept a restatement of the question as an answer.

The fixed question tree is mandatory; a required question cannot be skipped.
The agent may ask follow-ups, within these limits:

- at most 5 follow-ups per round (a round is one pass over the open frontier);
- at most 10 follow-ups per session;
- required-tree questions do not count toward either cap.

A follow-up that requires a technical decision (framework, protocol, storage,
infrastructure) is out of scope: drop it and leave the decision to planning.

## Coverage pass

Before `grill check`, scan the recorded answers against these categories. Ask a
follow-up only for a category that is partial, missing, or ambiguous, and only
when the answer changes what the owner gets or how it is verified.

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
an explicit non-goal already settles.

## Adversarial review

Once every required answer except `q.approval` is settled, dispatch the
`specter-grill-reviewer` subagent with:

- the session path `.specter/grill/<session-id>/session.json`;
- the repository root and the codebase context gathered for feasibility;
- the owner's intent and any scope instruction.

Before dispatching, inspect the repository read-only for the components,
conventions, and tests the requirement touches. Pass those paths and a short
summary. If the repository is unavailable or the context is incomplete, say so;
the reviewer must return `INCONCLUSIVE` for the codebase lens rather than invent
facts.

The reviewer is read-only and returns `Overall: PASS|FAIL|INCONCLUSIVE` plus
lens-tagged findings. It must not approve or edit anything. Save its findings as
a JSON array and record the result with `specter grill review`; the CLI stores
the findings hash and binds the review to the current spec and security hashes.

- `PASS`: record `--overall PASS` and continue to approval.
- `FAIL` or `INCONCLUSIVE`: turn each critical or major finding into a
  follow-up question, still within the caps. Record the answers, rerun
  `grill check`, and re-run the reviewer only when a finding is still
  unresolved.
- If the owner explicitly accepts a finding instead of fixing it, record the
  accepted risk in the relevant answer (`q.risks` or `q.security_privacy`) and
  run `grill review` with `--accepted-by` and `--accepted-reason`. Never
  silently drop a finding.
- If the reviewer is unavailable, report that the adversarial review could not
  run. Do not claim it passed. Ask the owner whether to accept that risk and
  record the acceptance on the review command.
- If the spec or `security_privacy` changes after the review, the review is
  stale; run it again before finalizing.

## Gates

- Ask in rounds: compute the frontier of questions whose prerequisites are
  settled, number them, and give a recommended answer for each.
- Never approve on the owner's behalf.
- Never hand off, compile, or create a tracker item before `grill finalize`
  returns an approved work order.
- Never change an approved acceptance criterion or `security_privacy`
  obligation without a new hash and a new owner approval.
- Never finalize without a current recorded review, including an explicit owner
  acceptance for a non-PASS review.
- Never write code, create branches, or open pull requests.

## Stop conditions

Stop and report when:

- the owner cannot answer a required question and wants to defer it;
- an acceptance criterion is not observable or has no verification;
- a test command is not an argv list or cannot run in the repository;
- the tracker/repository destination is missing;
- `grill check` reports findings other than the still-missing approval answer;
- `grill review` is missing, stale, or non-PASS without owner acceptance;
- the owner does not approve both exact hashes;
- a secret or personal data appears in an answer.

## Failure handling

- `grill next` fails: report the session ID and the error; do not guess.
- `grill check` fails: read each finding, ask the owner only the questions that
  resolve it, and rerun the check.
- `grill review` fails: report the error and do not claim the review passed.
- `grill finalize` fails: keep the session open; never bypass the hash or review
  check.
- The CLI is unavailable: stop. The skill must not emulate the state machine in
  prose.
