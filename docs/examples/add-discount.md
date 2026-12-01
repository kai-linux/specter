# Example: add a percentage discount

This walkthrough uses the sample application in
[`tests/fixtures/sample_app`](../../tests/fixtures/sample_app). It is a new,
minimal example written for this repository. The commands and outputs are
illustrative; timestamps, run ids, and durations vary.

The initial function ignores discounts:

```python
def total(cents: int) -> int:
    return cents
```

The acceptance test expects a 10 percent discount:

```python
def test_percentage_discount_reduces_the_total() -> None:
    assert total(10_000, discount_percent=10) == 9_000
```

## 1. Initialize and create the feature

```bash
specter init --name sample-app
specter new add-discount --title "Add percentage discount"
```

```text
Initialized specter project 'sample-app' at /work/sample-app
  config: .specter/local/config.json (created)
  rules:  .specter/local/rules.md (created)

Created feature 'add-discount' (draft)
  title:   Add percentage discount
  folder:  .specter/local/features/add-discount

Next: Write brief.md, then validate it.
      specter check brief add-discount
```

## 2. Write and validate the brief

`.specter/local/features/add-discount/brief.md` contains a problem statement, goals,
non-goals, constraints, risks, and at least one criterion:

```markdown
## Acceptance criteria

- Given a cart total of 10000 cents, when a 10 percent discount is applied,
  then the total is 9000 cents.
```

```bash
specter check brief add-discount
```

```text
brief check passed
stage: draft -> specified
stage: specified
```

An empty section, a missing heading, a TODO placeholder, or a criterion that is
not in Given/When/Then form exits 1 and lists the exact issue.

## 3. Write and validate the design and tasks

The design names the interface
`total(cents: int, discount_percent: int = 0) -> int`, the test strategy
(`pytest unit tests`), and a rollback. `tasks.json` contains one task with an
acceptance criterion and no dependencies.

```bash
specter check design add-discount
specter check plan add-discount
```

```text
design check passed
stage: specified
plan check passed: design.md and tasks.json are valid
stage: specified -> planned
stage: planned
```

A dependency cycle, missing dependency, duplicate id, empty acceptance list, or
non-`todo` status exits 1 and leaves the stage unchanged.

## 4. Approve and start the build

```bash
specter approve add-discount --gate design --by kai
specter approve add-discount --gate build --by kai
specter build start add-discount --by kai
```

```text
Recorded design approval by kai
stage: approved
Recorded build approval by kai
stage: approved
Build started by kai
stage: building
active task: T1
```

Approving the build before the design exits 2. Starting the build without the
build approval exits 2.

## 5. Record a red run, implement, record green

```bash
specter run add-discount --kind test --expect fail -- python -m pytest -q
```

```text
test run 20261201T080000Z-a1b2c3: fail (231 ms, exit 1)
expected fail: matched
stage: building
evidence: .specter/local/features/add-discount/evidence/20261201T080000Z-a1b2c3.json
log:      .specter/local/features/add-discount/runs/20261201T080000Z-a1b2c3.log
```

The implementation is written, then:

```bash
specter run add-discount --kind test --expect pass -- python -m pytest -q
specter task set add-discount T1 --status done
```

```text
test run 20261201T080004Z-d4e5f6: pass (240 ms, exit 0)
expected pass: matched
stage: building
...
Task T1 -> done
stage: built
all tasks done and latest test passed: stage -> built
```

Trying `task set ... --status done` before a passing test exits 1 and leaves the
task in progress. A green run before any red run is recorded and reported as a
status warning, but is allowed with a weak-evidence note.

## 6. Independent review and verification

The reviewer writes `.specter/local/features/add-discount/review.json`:

```json
{
  "schema_version": 1,
  "feature": "add-discount",
  "reviewer": "independent-reviewer",
  "findings": [
    {
      "severity": "minor",
      "code": "NOTE",
      "message": "The implementation is minimal and the acceptance test covers the change."
    }
  ]
}
```

Then:

```bash
specter verify add-discount
```

```text
Verification passed: add-discount is verified.
checks:
  PASS design_approval: approved by kai at ...
  PASS build_approval: approved by kai at ...
  PASS tasks_valid: tasks.json is valid
  PASS tasks_done: all tasks are done
  PASS review_present: review.json exists
  PASS review_valid: review.json is valid
  PASS review_blockers: no blocker findings
  PASS path_containment: all feature paths are inside the feature directory
  PASS test_run: run 20261201T080010Z-aa11bb: exit 0, result pass ...
  PASS lint_run: run 20261201T080010Z-cc22dd: exit 0, result pass ...
  PASS secret_scan: no known secret patterns found in feature artifacts
```

A blocker finding, a missing review, a failing test, a failing lint command, a
missing approval, or a recognised secret pattern exits 1, blocks the feature,
and writes a verification evidence record. Fix the cause, supply an unblock
reason, and verify again.

## 7. Inspect the result

```bash
specter status add-discount --json
```

The result includes `stage: "verified"`, task counts, approvals, the latest
verification run, the review summary, empty blockers, and
`next.action: "done"`. The evidence and logs remain under `.specter/local/` for audit.
