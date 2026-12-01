# Independent Implementation Plan — `specter`

> **How to use this document**
>
> This is the only input for a fresh implementation chat. Do not attach, paste, or
> open any existing similar repository, archive, notes, or transcript. The
> implementer must work from this functional plan alone.
>
> Project and command name: Specter. Do a name/trademark check before publishing.

---

## 1. Rules
1. Prefer the **Python standard library**. Python 3.12. Every third-party dependency needs a
   reason and a license note.
2. Record provenance continuously in `PROVENANCE.md`.
3. Do not commit or push until the user explicitly asks.
4. If a step is ambiguous, ask before inventing scope.

This plan describes **behaviour and constraints**, not another product’s
structure. Treat any resemblance to an existing tool as a signal to choose a
different design, not as a template.

---

## 2. Product definition

### Problem

Developers use Opencode for real changes for AI-native agentic development, but the path from a request to
verified code is often ad hoc: the requirement is vague, the plan is implicit,
tests are written after the fact, and there is no reproducible evidence of what
was checked. Teams need a lightweight, local, auditable workflow.

### Product

A Python 3.12 CLI plus a Opencode plugin (local inference) that manages a feature from a short
written brief through a reviewed design, task-by-task implementation, and
deterministic verification. The CLI owns files, state, command execution, and
evidence. Opencode owns reasoning and code writing.

### Target user

A developer working in a Git repository who wants a repeatable delivery loop
without a server, database, SaaS account, or network dependency.

### v0.1 scope

- One repository, one project root.
- One feature at a time (multiple features may exist, but only one active).
- Local files only; no network calls.
- Human approvals for design and build.
- Deterministic test/lint command execution and evidence capture.
- A single independent review artifact.
- Status, next-step guidance, and recovery from interrupted runs.

### Explicit non-goals for v0.1

- No autonomous commits, pushes, pull requests, or merges.
- No issue-tracker, wiki, chat, or CI integrations.
- No multi-repository orchestration.
- No code-graph, cost-tracking, or analytics integrations.
- No unattended “auto-approve” mode.
- No web UI, server, database, or telemetry.
- No model API calls from the CLI. The CLI is deterministic.

### Success criteria

A developer can run:

```text
specter init
specter new add-discount --title "Add percentage discount"
# write brief.md, run specter check brief
# write design.md + tasks.json, run specter check plan
specter approve add-discount --gate design --by kai
specter approve add-discount --gate build --by kai
# write failing test, run specter run ... --expect fail
# implement, run specter run ... --expect pass
specter verify add-discount
specter status
```

…and get a verified feature with inspectable artifacts, command logs, exit
codes, and a machine-readable evidence record — without the CLI touching git or
the network.

---

## 3. Terminology and artifact layout

| Term | Meaning |
|---|---|
| Project root | Directory containing `.specter/local/` |
| Feature | One unit of work with a stable slug |
| Brief | Problem, goals, non-goals, acceptance criteria, constraints |
| Design | Approach, interfaces, task breakdown, test strategy, risks |
| Task | One implementable unit with an owner-free status and dependencies |
| Run | One captured command execution |
| Evidence | Machine-readable record of a run or verification |
| Gate | Explicit human approval that unlocks the next stage |

### Directory layout

```text
<project-root>/
  .specter/local/
    config.json
    rules.md
    features/
      <slug>/
        brief.md
        design.md
        tasks.json
        state.json
        review.json            # written by the reviewer step
        evidence/
          <run-id>.json
        runs/
          <run-id>.log
  src/
  tests/
  pyproject.toml
```

The tool must not create or modify anything outside `.specter/local/` except when the
user explicitly runs an installer command.

### Stage model

```text
draft -> specified -> planned -> approved -> building -> built -> verified
                                  |            |          |
                                  +--> blocked <+----------+
```

| Stage | Entered when |
|---|---|
| `draft` | Feature directory created |
| `specified` | `brief.md` passes structural validation |
| `planned` | `design.md` and `tasks.json` pass validation |
| `approved` | Design gate approved |
| `building` | Build gate approved and at least one task is `in_progress` |
| `built` | Every task is `done` and the latest test run passed |
| `verified` | `verify` passes all checks |
| `blocked` | A gate refuses, a command fails, or the user blocks the feature |

Only the transitions in the table above are legal. The CLI must reject anything
else with exit code `2` and a clear message.

### Task statuses

`todo`, `in_progress`, `done`, `blocked`.

A task may move to `in_progress` only when every `depends_on` task is `done`.
A task may move to `done` only when its `acceptance` list is non-empty and the
feature has a passing test run recorded after the task started.

---

## 4. Architecture

### Python package

Use a `src/` layout:

```text
src/specter/
  __init__.py
  __main__.py
  cli.py
  config.py
  paths.py
  state.py
  features.py
  brief.py
  design.py
  tasks.py
  runner.py
  evidence.py
  verify.py
  review.py
  doctor.py
  errors.py
```

### Responsibilities

| Module | Responsibility |
|---|---|
| `cli.py` | `argparse` command tree, exit codes, human/JSON output |
| `config.py` | Load/validate `.specter/local/config.json`; defaults; write on init |
| `paths.py` | Resolve project root, feature root, containment, slug validation |
| `state.py` | Load/save `state.json`; transition table; atomic writes |
| `features.py` | Create/list features; derive next step |
| `brief.py` | Validate `brief.md` sections and acceptance criteria |
| `design.py` | Validate `design.md` required sections |
| `tasks.py` | Load/validate `tasks.json`; dependency graph; status changes |
| `runner.py` | Execute argv lists with timeout, capture, truncation, redaction |
| `evidence.py` | Build, hash, write evidence JSON and run log |
| `verify.py` | Gate checks; run test/lint; validate review; set stage |
| `review.py` | Validate `review.json` schema and blocker list |
| `doctor.py` | Config/path/state diagnostics |
| `errors.py` | Typed errors mapped to exit codes |

### Data flow

1. An Opencode skill explains the step to the human and writes the Markdown
   artifact (brief/design/review) using its own new prompt text.
2. The skill calls the CLI to validate the artifact and advance state.
3. The CLI never calls an LLM, never commits, never pushes, and never writes
   outside `.specter/local/`.
4. The CLI returns a small, stable JSON object when `--json` is used, so skills
   can branch without parsing prose.

### Opencode plugin

```text
plugin/
  skills/
    specter-init/SKILL.md
    specter-new/SKILL.md
    specter-next/SKILL.md
    specter-status/SKILL.md
    specter-spec/SKILL.md
    specter-plan/SKILL.md
    specter-build/SKILL.md
    specter-verify/SKILL.md
    specter-fix/SKILL.md
  agents/
    planner.md
    builder.md
    reviewer.md
```

Opencode discovers skills in `.opencode/skills/` and agents in
`.opencode/agents/`. `specter install-plugin` copies the bundled files there
explicitly; it is the only command that writes outside `.specter/local/`.

Every skill must state: purpose, required inputs, exact CLI calls, gates,
stop conditions, and what to do on a failed check. Write all prompt text from
scratch from this plan.

---

## 5. Phase 0 — Bootstrap

**Deliverables**

- New directory, `git init`, `.gitignore`, `README.md`, `LICENSE`,
  `PROVENANCE.md`.
- `pyproject.toml` using a PEP 517 backend (e.g. hatchling), `requires-python =
  ">=3.12"`, no runtime dependencies, dev dependencies: `pytest`, `ruff`,
  `mypy`, `build`.
- `src/specter/__init__.py`, `__main__.py`, `cli.py` with `--version`.
- `tests/test_cli.py`.

**Steps**

1. Create the project and virtual environment with `python -m venv`,
   then install the editable package and dev dependencies with `pip`.
2. Implement `specter --version` and `python -m specter --version`.
3. Add `ruff` and `mypy` configuration.
4. Write `PROVENANCE.md`:

```markdown
# Provenance

- Date:
- Implementer:
- Sources: public Python documentation, pytest documentation, general software
  engineering concepts.
- I did not copy source code, prompts, documentation, examples, or tables from
  any existing similar tool.
- Third-party code: none / list with license.
```

**Acceptance**

- `python -m pytest` passes.
- `python -m ruff check .` passes.
- `python -m mypy src` passes.
- The CLI runs with no third-party runtime dependency.

---

## 6. Phase 1 — Config, paths, errors

**Deliverables**

- `config.json` schema and defaults.
- `init` command that writes `.specter/local/config.json`, `.specter/local/rules.md`, and
  `.specter/local/features/`.
- Slug validation and path containment.
- Typed errors and exit codes.

**Config shape**

```json
{
  "schema_version": 1,
  "project": {
    "name": "sample",
    "language": "python"
  },
  "commands": {
    "test": ["pytest", "-q"],
    "lint": ["ruff", "check", "."]
  },
  "limits": {
    "command_timeout_seconds": 600,
    "max_output_bytes": 200000
  }
}
```

**Rules**

- Slug: `^[a-z0-9][a-z0-9-]{0,63}$`; reject `..`, `/`, `\`, NUL, leading `-`.
- Resolve every path with `Path.resolve()` and require it to be inside the
  project root.
- Reject symlinks that escape the feature directory.
- Write JSON and state files atomically: write to a temporary file in the same
  directory, `fsync`, then `os.replace`.
- Exit codes: `0` success, `1` check failed, `2` usage/config error, `3`
  unexpected internal error.

**Tests**

- Valid init creates the expected tree.
- Invalid slug is rejected.
- `../` and absolute paths are rejected.
- Symlink escape is rejected.
- Missing/corrupt config produces a clear error.
- `init` is idempotent and preserves existing config.

**Acceptance**

- `specter init` works in an empty directory and in an existing Git repo.
- All path tests pass.

---

## 7. Phase 2 — State machine

**Deliverables**

- `state.json` load/save with schema version.
- Transition table and validation.
- Timestamps in UTC ISO 8601.
- Approval records.

**State shape**

```json
{
  "schema_version": 1,
  "feature": "add-discount",
  "stage": "draft",
  "created_at": "2026-12-01T08:00:00Z",
  "updated_at": "2026-12-01T08:00:00Z",
  "approvals": {
    "design": {"by": "kai", "at": "..."},
    "build": {"by": "kai", "at": "..."}
  },
  "blocked_reason": null
}
```

**Rules**

- Unknown stage or missing schema version is a config error.
- Every transition updates `updated_at`.
- `blocked` records a non-empty reason.
- Resuming from `blocked` requires an explicit command and a reason.
- No transition may skip a gate.

**Tests**

- Legal transitions succeed.
- Illegal transitions fail with exit code `2`.
- Corrupt JSON fails closed.
- Atomic write leaves no partial file after a simulated interruption.
- Timestamps are monotonic.

**Acceptance**

- The full legal path can be driven by tests without any LLM.

---

## 8. Phase 3 — `init`, `new`, `status`

**Commands**

```text
specter init [--name NAME]
specter new SLUG --title "Short title"
specter status [SLUG] [--json]
```

**Behaviour**

- `init` creates config, rules, and the features directory.
- `new` creates `features/<slug>/` with a starter `brief.md`, `design.md`,
  empty `tasks.json`, and `state.json` in `draft`. It refuses duplicates.
- `status` prints stage, next action, task counts, latest run result, and any
  blockers. `--json` returns a stable object.
- `next` logic is a pure function with a table of stage → next action; it must
  not guess missing artifacts.

**Tests**

- `init` → `new` → `status` e2e in a temp directory.
- Duplicate feature fails.
- `status` with no features is valid.
- `status --json` is parseable and stable.

**Acceptance**

- A new user can see exactly what to do next.

---

## 9. Phase 4 — Brief and design validation

**Templates**

- `templates/brief.md` with sections: Problem, Goals, Non-goals, Acceptance
  criteria, Constraints, Risks.
- `templates/design.md` with sections: Approach, Interfaces, Data changes,
  Task breakdown, Test strategy, Rollback.
- `templates/tasks.json` with `schema_version`, `tasks` array.

**Brief validation**

- All required headings exist once.
- At least one acceptance criterion in `Given / When / Then` form.
- No empty goals.
- No unresolved placeholders such as `TODO` or `<...>`.

**Design validation**

- Required headings exist.
- At least one interface or data change is named.
- Test strategy names the command or test type.
- Rollback is non-empty.

**Commands**

```text
specter check brief SLUG
specter check design SLUG
```

**Tests**

- A valid brief passes; each missing section fails.
- A brief with no acceptance criteria fails.
- A design with no test strategy fails.
- Validation does not modify files.

**Acceptance**

- `specified` is set only after a passing brief check.
- `planned` is set only after passing design and task checks.

---

## 10. Phase 5 — Tasks and approvals

**`tasks.json` shape**

```json
{
  "schema_version": 1,
  "tasks": [
    {
      "id": "T1",
      "title": "Add discount calculation",
      "status": "todo",
      "depends_on": [],
      "acceptance": ["Given ... When ... Then ..."]
    }
  ]
}
```

**Validation**

- IDs unique, non-empty, stable.
- Every dependency exists.
- No cycles (topological sort).
- At least one task.
- Every task has at least one acceptance criterion.

**Commands**

```text
specter check plan SLUG
specter approve SLUG --gate design|build --by NAME
specter build start SLUG --by NAME
specter task set SLUG TASK_ID --status todo|in_progress|done|blocked
```

**Rules**

- `design` approval requires `planned`.
- `build` approval requires `design` approval.
- `build start` requires `build` approval.
- A task may start only when dependencies are done.
- `done` requires a passing test run recorded after the task started.

**Tests**

- Cycle detection.
- Missing dependency.
- Build blocked without approval.
- Task blocked by unfinished dependency.
- Approval is idempotent but records the latest actor/time.

**Acceptance**

- Gates cannot be bypassed through the CLI.

---

## 11. Phase 6 — Command runner and evidence

**Command**

```text
specter run SLUG --kind test|lint|verify --expect pass|fail|any -- CMD [ARG...]
```

**Runner requirements**

- Accept an argv list only; never `shell=True`.
- Run in the project root unless `--cwd` is supplied and contained.
- Apply timeout and kill the process group.
- Capture stdout/stderr, truncate at the configured cap, and note truncation.
- Redact common secret patterns from logs before writing.
- Record exit code, duration, command, cwd, timestamps, and hashes.

**Evidence shape**

```json
{
  "schema_version": 1,
  "run_id": "20261201T080000Z-a1b2c3",
  "feature": "add-discount",
  "kind": "test",
  "command": ["pytest", "-q"],
  "cwd": ".",
  "expect": "fail",
  "exit_code": 1,
  "result": "fail",
  "matched_expectation": true,
  "duration_ms": 1234,
  "started_at": "...",
  "finished_at": "...",
  "stdout_sha256": "...",
  "stderr_sha256": "...",
  "stdout_bytes": 123,
  "stderr_bytes": 0,
  "truncated": false,
  "artifacts": {
    "brief.md": "sha256...",
    "design.md": "sha256...",
    "tasks.json": "sha256..."
  }
}
```

**TDD contract**

- `--expect fail` succeeds only when exit code is non-zero.
- `--expect pass` succeeds only when exit code is zero.
- `--expect any` records the result without judging.
- A green run before any red run is allowed but reported as a warning in
  `status`; v0.1 does not hard-block it.

**Tests**

- Passing and failing commands.
- Expectation mismatch returns exit code `1`.
- Timeout returns a failed run with a clear reason.
- Command not found is captured, not crashed.
- Shell metacharacters are passed literally.
- Large output is truncated and marked.
- Logs do not contain a planted fake token.

**Acceptance**

- Evidence is reproducible from the command and artifacts.

---

## 12. Phase 7 — Verification

**Command**

```text
specter verify SLUG
```

**Checks**

1. Design and build approvals exist.
2. Every task is `done`.
3. `tasks.json` is valid.
4. The latest test run is green.
5. The latest lint run is green, if configured.
6. `review.json` exists, validates, and has no blockers.
7. No feature path escapes the project root.
8. No artifact contains a known secret pattern.

**`review.json` shape**

```json
{
  "schema_version": 1,
  "feature": "add-discount",
  "reviewer": "independent-reviewer",
  "findings": [
    {
      "severity": "blocker|major|minor",
      "code": "AC_NOT_COVERED",
      "message": "Acceptance criterion 2 has no test.",
      "path": "tests/test_calc.py",
      "line": 10
    }
  ]
}
```

**Behaviour**

- `verify` runs the configured test and lint commands itself and records fresh
  evidence; it does not trust old logs.
- A blocker finding fails verification.
- `major` and `minor` findings are reported but do not fail v0.1.
- On failure, the stage becomes `blocked` with a reason.
- On success, the stage becomes `verified`.

**Tests**

- Missing approval fails.
- Incomplete tasks fail.
- Failing test fails.
- Blocker review fails.
- Clean run sets `verified`.
- Verify never writes outside `.specter/local/`.

**Acceptance**

- `verified` means the checks actually ran, not merely that files exist.

---

## 13. Phase 8 — Opencode plugin

**Deliverables**

- Nine Opencode skills (`specter-init` … `specter-fix`) and three agents
  (`planner`, `builder`, `reviewer`).
- An explicit `specter install-plugin` command that copies the bundle into
  `.opencode/skills/` and `.opencode/agents/` without overwriting by default.
- A local install/smoke-test guide (`docs/opencode-plugin.md`).

**Skill responsibilities**

| Skill | Responsibility |
|---|---|
| `specter-init` | Explain setup, run `specter init`, review generated rules |
| `specter-new` | Collect a title and slug, create the feature, open the brief |
| `specter-next` | Read `status --json`, run exactly one next step, then stop |
| `specter-status` | Show human-readable status and blockers |
| `specter-spec` | Draft `brief.md` with the user, validate it, no guessing |
| `specter-plan` | Draft `design.md` and `tasks.json`, validate, ask for design approval |
| `specter-build` | Pick the next eligible task, require build approval, enforce red/green |
| `specter-verify` | Dispatch an independent reviewer, run `specter verify`, report |
| `specter-fix` | Targeted repairs after a failed verification, max 3 attempts |

**Agent responsibilities**

- `planner`: read the brief and repository, propose design and tasks, no code.
- `builder`: one task at a time, tests first, no scope expansion.
- `reviewer`: read-only, independent, checks acceptance coverage, tests, design
  adherence, secrets, and security; writes `review.json`.

**Rules**

- Skills must not auto-approve gates.
- Skills must not commit or push.
- A skill that cannot determine the next step stops and reports.
- All prompt text is newly written; do not paraphrase an existing prompt.

**Manual acceptance**

- In a fresh Opencode project, install the bundle with
  `specter install-plugin`, invoke `@specter-init`, then `@specter-new`,
  complete one small feature, and verify.
- Confirm the CLI refused at least one illegal transition and one missing
  approval.

---

## 14. Phase 9 — End-to-end harness

**Fixture**

`tests/fixtures/sample_app/`:

- `pyproject.toml`
- `src/sample/price.py` with a `total()` function
- `tests/test_price.py` with one test that fails until the feature is built
- `.specter/local/` created by `specter init`

**Scripted agent**

`tests/e2e/fake_agent.py` edits files deterministically. No model calls. This
proves the CLI and artifacts independently of Opencode.

**Scenario**

1. `specter init`
2. `specter new add-discount --title "Add percentage discount"`
3. Write a valid `brief.md`; `specter check brief`.
4. Write a valid `design.md` and `tasks.json`; `specter check plan`.
5. Approve design; approve build; start build.
6. Write a failing test; `specter run --kind test --expect fail`.
7. Implement; `specter run --kind test --expect pass`.
8. Mark task done; write `review.json` with no blockers.
9. `specter verify`; assert `verified`.
10. `specter status --json`; assert stage and counts.

**Negative scenarios**

- Missing approval → verification refused.
- Failing test → verification blocked.
- Blocker review finding → verification blocked.
- Path traversal slug → rejected.
- Command with `;` and `&&` → passed literally, not executed by a shell.
- Interrupted state write → no corrupt JSON.
- Fake token in output → redacted in log.
- Duplicate feature → rejected.

**Acceptance**

- The scripted e2e passes on Linux, macOS, and Windows.
- The fixture contains no copied content; it is a new sample app.

---

## 15. Phase 10 — Hardening

- Fuzz slug and path handling with short property-style tests.
- Test symlink, hardlink, and `..` escapes.
- Test very long output, non-UTF-8 output, and missing binaries.
- Test read-only directories and disk-full error paths where practical.
- Verify no environment dump is written to logs.
- Verify file permissions for `.specter/local/` are owner-only where the OS supports
  it.
- Run `ruff`, `mypy`, and `pytest` in CI on all three OSes.
- Add a `SECURITY.md` with the threat model: local-only, no network, no secret
  storage, command execution is user-configured.

---

## 16. Phase 11 — Packaging and release

**Deliverables**

- `README.md`: problem, quick start, commands, artifacts, security model,
  non-goals.
- `docs/architecture.md`, `docs/security.md`, `docs/provenance.md`,
  `docs/examples/`.
- GitHub Actions matrix: Python 3.12, Ubuntu/macOS/Windows.
- `python -m build` produces a wheel and sdist.
- Installing the wheel into a fresh virtual environment with `pip` and running
  `specter --version` succeeds.
- `LICENSE` chosen by the owner; if any third-party code is present, its notice
  is included.
- Tag `v0.1.0` only after all e2e tests pass.

**Release checklist**

- [ ] No original code, prompts, docs, or examples copied.
- [ ] `PROVENANCE.md` complete.
- [ ] License present and consistent.
- [ ] Tests pass on all three OSes.
- [ ] `specter init` → `verify` e2e passes.
- [ ] No secrets, personal data, internal hostnames, or customer names.
- [ ] README quick start works from a clean checkout.
- [ ] No commit/push performed without the user's explicit instruction.

---

## 17. Definition of done for v0.1

- [ ] A new user can install and run the CLI with Python 3.12 only.
- [ ] A full feature can move from `draft` to `verified` with explicit approvals.
- [ ] Every verification check is backed by a recorded run.
- [ ] Illegal transitions and missing approvals are impossible through the CLI.
- [ ] Path traversal and shell injection are covered by tests.
- [ ] The plugin works in a fresh Opencode project.
- [ ] The repo contains a license, provenance log, security notes, and examples.
- [ ] No existing implementation's text or code was copied.

---

## 18. Kickoff prompt for the fresh chat

Paste the following into a **new, empty chat**. Do not attach the old repository,
the ZIP, the session logs, or this conversation.

```text
You are the independent implementer of a new Python 3.12 project called
`specter`. I will give you a functional implementation plan. You have not seen
any other implementation of this concept, and you must not search for, read, or
copy one. Work in a new empty directory. Do not attach or read any existing
repository, archive, notes, or transcript.

Follow the plan phase by phase. After each phase:
1. run the tests, linters, and type checks;
2. show the commands and the results;
3. update PROVENANCE.md;
4. stop and report before starting the next phase.

Rules:
- Python 3.12, standard library first.
- Do not copy code, prompts, documentation, examples, tables, or output formats
  from any existing tool.
- Do not commit, push, or publish unless I explicitly ask.
- Ask before inventing scope or making an irreversible choice.
- If a step feels like reconstructing a known implementation, redesign it.

Start with Phase 0 only. Then wait for my confirmation.

Here is the plan:
<PASTE THE FULL PLAN HERE>
```

---

## 19. Suggested phase checkpoints

| Checkpoint | Review question |
|---|---|
| After Phase 2 | Can the state machine be driven entirely by tests without an LLM? |
| After Phase 5 | Can any gate be bypassed by editing files or calling the CLI directly? |
| After Phase 7 | Does `verified` actually prove that commands ran? |
| After Phase 8 | Do the skills work without copying prompt text? |
| After Phase 9 | Does the scripted e2e pass on all three OSes? |
| After Phase 10 | Are traversal, injection, and secret-log cases covered? |
| Before release | Is provenance complete and the license correct? |

---

## 20. Notes on independence

- Functional behaviour can be similar to other tools; **expression must be new**.
- A translation or close paraphrase is still a derivative. If the goal is a
  fully independent work, write from this plan, not from another codebase.
- A true clean-room requires an implementer who has not seen the prior source.
  A fresh chat is a good start, but only if the prior source and notes are not
  pasted into it.
- Keep `PROVENANCE.md` dated and factual. If any third-party code is used, list
  it with its license.
- This plan is a technical independence plan, not a legal opinion.
