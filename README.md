# Specter

> **Direction.** Specter is the public contract layer for approved work orders.
> The local CLI documented here remains supported while that layer is
> implemented; see [docs/architecture.md](docs/architecture.md) and
> [docs/work-order.md](docs/work-order.md).

`specter` is a local command line tool for moving a software feature through a
repeatable, auditable delivery loop:

```text
brief -> design -> approval -> build -> verification
```

The CLI owns files, state, command execution, and evidence. Your coding agent
owns reasoning and code writing. `specter` never calls a model or git. The only
network path is an explicitly selected tracker adapter in `specter handoff
--execute`; dry-run is the default.

## Why

A feature request often turns into code through an implicit plan, tests written
after the fact, and no durable record of what was checked. `specter` makes the
loop explicit:

- a short written brief with testable acceptance criteria;
- a reviewed design and a dependency-aware task list;
- explicit human approval gates;
- captured red/green command runs with logs and hashes;
- an independent review artifact;
- a `verify` command that actually runs the checks before reporting success.

Everything lives in `.specter/local/` inside your repository, so the artifacts can be
read, diffed, and reviewed like code.

## Requirements

- Python 3.12 or newer with `pip` (and `venv` for a local environment)
- Git (recommended, but `specter` never runs git commands)

No runtime dependencies. Development uses `pytest`, `ruff`, `mypy`, and `build`.
The only Python tooling required is `pip` and a virtual environment.

## Quick start

From this repository:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
specter init
specter new add-discount --title "Add percentage discount"
```

Or install it into any Python 3.12 virtual environment:

```bash
python -m pip install .
specter --version
```

### Install from a clone on a server

`requirements.txt` installs the checkout itself and is meant to be run from the
repository root:

```bash
git clone --branch v0.2.0 --depth 1 <repository-url> specter
cd specter
python3.12 -m venv /opt/specter/venv
/opt/specter/venv/bin/python -m pip install --upgrade pip
/opt/specter/venv/bin/python -m pip install -r requirements.txt
/opt/specter/venv/bin/specter --version
```

Specter is not published on PyPI for v0.2; use the clone, a source install, or
the wheel attached to the release.

To install a built wheel:

```bash
python -m pip install dist/specter-0.2.0-py3-none-any.whl
```

In an existing project:

```bash
cd /path/to/project
specter init
specter new add-discount --title "Add percentage discount"
```

Then fill in `.specter/local/features/add-discount/brief.md` and let your agent (or
yourself) drive the loop:

```bash
specter check brief add-discount
specter check design add-discount      # optional standalone design check
specter check plan add-discount
specter approve add-discount --gate design --by kai
specter approve add-discount --gate build --by kai
specter build start add-discount --by kai
specter run add-discount --kind test --expect fail -- pytest -q
# ... write the implementation ...
specter run add-discount --kind test --expect pass -- pytest -q
specter task set add-discount T1 --status done
# ... write review.json ...
specter verify add-discount
specter status add-discount
```

`specter status` always tells you the single next action.

## Upgrading from `deliver`

The distribution, Python package, and command are now `specter`. The `deliver`
console script stays as a deprecated compatibility alias for one release, so
existing scripts keep working.

A project that still has `.delivery/` state keeps working as well. Run
`specter migrate` (or `specter init`) to move it to `.specter/local/`. If both
directories exist, migration refuses to merge them and explains how to resolve
it, so no state is silently overwritten.

## Commands

| Command | Purpose |
|---|---|
| `specter init [--name NAME]` | Create `.specter/local/` in the current project; migrates legacy `.delivery/` state. |
| `specter migrate [--json]` | Rename legacy `.delivery/` state to `.specter/local/`. |
| `specter new SLUG --title T` | Create a feature in `draft`. |
| `specter status [SLUG] [--json]` | Show stage, approvals, task counts, latest run, blockers, next action. |
| `specter check brief SLUG` | Validate `brief.md`; advances `draft -> specified`. |
| `specter check design SLUG` | Validate `design.md` without changing the stage. |
| `specter check plan SLUG` | Validate `design.md` + `tasks.json`; advances `specified -> planned`. |
| `specter approve SLUG --gate design\|build --by NAME` | Record a human gate approval. |
| `specter build start SLUG --by NAME` | Enter `building`; starts the first eligible task. |
| `specter task set SLUG TASK_ID --status ...` | Change a task status with dependency and evidence checks. |
| `specter run SLUG --kind test\|lint\|verify --expect pass\|fail\|any -- CMD...` | Execute an argv list, capture evidence, and check the expectation. |
| `specter verify SLUG` | Run all verification checks, including fresh test/lint runs and review validation. |
| `specter block SLUG --reason R` / `specter unblock SLUG --reason R` | Explicitly block or resume a feature. |
| `specter install-plugin [--target DIR] [--force]` | Explicitly install the Opencode skill/agent/template bundle into `.opencode/`. |
| `specter doctor [--json]` | Diagnose config, paths, state, and artifact integrity. |
| `specter work-order validate --path FILE [--json]` | Validate a Specter work-order contract; exits 1 on findings. |
| `specter grill start\|next\|record\|review\|check\|finalize ...` | Run a deterministic requirements session, record the adversarial review, and freeze an approved order. |
| `specter compile --feature SLUG ...` | Compile an approved local feature into `.specter/orders/<id>/`. |
| `specter handoff --work-order FILE --repo PATH ...` | Validate an order and dry-run or create its tracker item. |
| `specter verify-work-order --work-order FILE --repo PATH --evidence-out FILE` | Headless post-run gate; writes `verification.json`. |
| `specter ledger verify [--path FILE] [--json]` | Verify the hash-chained audit ledger. |

Every command that reports structured data also accepts `--json` (place it
before `--` for `run`). JSON output is stable and intended for agents.

Exit codes: `0` success, `1` check failed, `2` usage/config/state error, `3`
unexpected internal error.

## Contract layer (work orders)

The local loop above is unchanged. The contract layer turns intent into an
approved, hash-verified work order under `.specter/` and verifies the result:

```bash
specter grill start --intent "Refunds within 14 days" --owner Kai
specter grill next --session grill-20261201-refunds-within-14-days --json
specter grill record --session grill-20261201-refunds-within-14-days \
  --question q.problem --answer "..."
specter grill check --session grill-20261201-refunds-within-14-days --json
# once the requirement answers are settled, dispatch the reviewer and record it
specter grill review --session grill-20261201-refunds-within-14-days \
  --overall PASS --findings-file findings.json --json
# show both reported hashes to the owner, then record their approval
specter grill record --session grill-20261201-refunds-within-14-days \
  --question q.approval --answer "approve <session> sha256:... sha256:..."
specter grill finalize --session grill-20261201-refunds-within-14-days \
  --by Kai --confirm-hash sha256:... --confirm-security-hash sha256:...
specter handoff --work-order .specter/orders/wo-.../work-order.json --repo . --json
specter verify-work-order --work-order .specter/orders/wo-.../work-order.json \
  --repo . --evidence red-green.json --evidence-out verification.json
```

An approved local feature can be compiled directly instead of using the grill:

```bash
specter compile --feature add-discount --owner kai \
  --repository https://bitbucket.example.com/scm/proj/app.git \
  --base-branch main --tracker file --json
```

The adversarial review is recorded in the session and the audit ledger; a
missing, stale, or non-PASS review blocks finalization unless the owner records
an explicit accepted risk. The approval covers the spec hash and a separate
security/privacy hash.

Local `specter build` is a **task-level test gate**: it requires a passing run
that finished after the task started, not a recorded red-before-green pair.
Contract mode (`specter verify-work-order`) enforces the full red/green proof.
Record the red run anyway; the independent reviewer treats missing red evidence
as a major finding.

`handoff` is a dry run unless `--execute` is passed. Jira and Confluence read
credentials from `JIRA_*` and `CONFLUENCE_*` environment variables and never
write them to disk. `verify-work-order` runs the approved commands fresh and
writes a machine-readable `verification.json`.

## Audit ledger

Approvals, reviews, handoffs, and verification results append hash-chained
events to `.specter/ledger.jsonl`:

- `grill.reviewed` — reviewer, overall result, and findings hash;
- `work_order.approved` — grill or compile approval, with both hashes;
- `work_order.handed_off` — tracker, item, and dry-run flag;
- `work_order.verification` — gate outcome and failed check IDs.

```bash
specter ledger verify --json
```

The ledger stores identifiers, hashes, and outcomes only; it never stores spec
bodies, credentials, or command output. A broken chain is a hard failure.

## Artifacts

```text
.specter/local/
  config.json                 project commands and limits
  rules.md                    project-specific working rules
  features/<slug>/
    brief.md                  problem, goals, acceptance criteria
    design.md                 approach, interfaces, test strategy, rollback
    tasks.json                dependency-aware task list
    state.json                stage, approvals, blockage
    review.json               independent review findings
    evidence/<run-id>.json    machine-readable run/verification records
    runs/<run-id>.log         captured command output
```

## Security model

- Local by default: no server, database, telemetry, or model calls. Network
  access exists only in the opt-in tracker adapters of `handoff --execute`.
- Commands are user-configured argv lists; `specter` never uses a shell.
- Command output is truncated at a configurable limit and scanned for common
  secret patterns before it is written to disk.
- `.specter/local/` and its files are created owner-only on POSIX systems.
- `specter` does not commit, push, open pull requests, or modify source code.
  Local commands write inside `.specter/local/`; the contract commands write
  under `.specter/orders/` and `.specter/grill/`, and `handoff` writes tracker
  records next to the order.
- `verify` fails if a feature artifact contains a known secret pattern.

See [SECURITY.md](SECURITY.md) for the threat model.

## Opencode plugin

The `plugin/` directory contains an [Opencode](https://opencode.ai) plugin bundle:
agents, commands, and instructions that drive the CLI one step at a time. The
CLI remains usable on its own; the plugin is a convenience and never approves a
gate automatically.

Install it from the project root:

```bash
specter init
specter install-plugin
```

This writes thirteen skills, four agents, and three templates under
`.opencode/`; it is the only command that writes outside `.specter/local/`, and
it refuses to overwrite existing files unless `--force` is passed. See
[docs/opencode-plugin.md](docs/opencode-plugin.md) for discovery, invocation,
agent permissions, and a smoke test. The `specter-grill` skill dispatches the
read-only `specter-grill-reviewer` before the owner approves the spec and
security/privacy hashes.

## Non-goals (v0.2)

- No autonomous commits, pushes, pull requests, or merges.
- No tracker workflow transitions, chat, or CI integration; tracker writes are
  limited to the explicit `handoff` adapters.
- No multi-repository orchestration.
- No code graph, cost tracking, or analytics.
- No unattended auto-approval.
- No web UI, server, database, or telemetry.
- No model API calls from the CLI.

## Documentation

- [Specter architecture and boundaries](docs/architecture.md)
- [Security guide](docs/security.md)
- [Threat model](SECURITY.md)
- [Opencode plugin and smoke test](docs/opencode-plugin.md)
- [Walkthrough example](docs/examples/add-discount.md)
- [Work-order contract](docs/work-order.md)
- [Grill protocol](docs/grill.md)
- [Evidence, hashes, and the ledger](docs/evidence.md)
- [Execution-layer integration contract](docs/execution-layer-integration.md)
- [Provenance](PROVENANCE.md)
- [Release checklist](docs/release.md)

## Development

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest
```

The end-to-end suite copies `tests/fixtures/sample_app/` to a temporary
directory, uses `tests/e2e/fake_agent.py` to make deterministic edits, and
drives the real CLI from `init` to `verified`. No model or network is involved.

The wheel has no runtime dependencies, so an offline or UBI8 host can install a
locally built wheel with `python -m pip install --no-index dist/*.whl`. Building
in place needs the `build` extra and hatchling; if the network is restricted,
build the wheel in CI or on another machine and copy it over.

Build a release:

```bash
python -m build
```

If you already have the build backend available and want only a wheel:

```bash
python -m pip wheel --no-deps --wheel-dir dist .
```

## License

MIT. See [LICENSE](LICENSE).
