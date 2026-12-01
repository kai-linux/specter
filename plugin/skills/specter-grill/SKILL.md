---
name: specter-grill
description: Requirements interview with the intent owner, producing an approved Specter work order. Use before compile or handoff.
---

# Specter Grill

## Purpose

Turn a loose intent into an approved, testable work order. Interview the intent
owner, challenge vague answers, and stop only when the frontier of decisions is
empty and the owner approves the exact spec hash.

The interview method is adapted from Matt Pocock's `grilling` skill (MIT). The
original license is retained in `plugin/licenses/mattpocock-skills-MIT.txt` and
`plugin/THIRD_PARTY_NOTICES.md`. This adaptation adds Specter's deterministic
session, acceptance-criteria validation, and owner approval hash.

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
specter grill finalize --session <session-id> --by "<owner>" --confirm-hash "<sha256:...>"
```

If `specter grill` is unavailable in this build, stop and report that the grill
CLI is not implemented. Do not fabricate a session, hash, or approval.

## Gates

- Ask in rounds: compute the frontier of questions whose prerequisites are
  settled, number them, and give a recommended answer for each.
- Never approve on the owner's behalf.
- Never hand off, compile, or create a tracker item before `grill finalize`
  returns an approved work order.
- Never change an approved acceptance criterion without a new hash and a new
  owner approval.
- Never write code, create branches, or open pull requests.

## Stop conditions

Stop and report when:

- the owner cannot answer a required question and wants to defer it;
- an acceptance criterion is not observable or has no verification;
- a test command is not an argv list or cannot run in the repository;
- the tracker/repository destination is missing;
- `grill check` reports findings;
- the owner does not approve the exact hash;
- a secret or personal data appears in an answer.

## Failure handling

- `grill next` fails: report the session ID and the error; do not guess.
- `grill check` fails: read each finding, ask the owner only the questions that
  resolve it, and rerun the check.
- `grill finalize` fails: keep the session open; never bypass the hash check.
- The CLI is unavailable: stop. The skill must not emulate the state machine in
  prose.
