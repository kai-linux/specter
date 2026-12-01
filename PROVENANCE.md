# Provenance

- Date: 2026-12-01
- Implementer: DeepSeek Harness agent (lead), working for Kai
- Project: Specter, a local feature-delivery CLI and Opencode
  skill/agent bundle
- Basis: the functional plan for the initial implementation, retained in Git
  history as design provenance.

## Sources

- The functional implementation plan for the initial build (retained in Git
  history).
- Public Python 3.12 documentation for the standard library modules used here.
- Public pytest documentation.
- Public JSON Schema 2020-12 documentation for the field constraints supplied in
  `schemas/work-order.schema.json`; the validator is hand-written and uses no
  schema library.
- Public Opencode V2 documentation, used only to learn the integration format
  for skills, agents, commands, and plugins:
  <https://opencode.ai/docs/skills/>, <https://opencode.ai/docs/agents/>,
  <https://opencode.ai/docs/commands/>, <https://opencode.ai/docs/plugins/>,
  <https://opencode.ai/docs/build/plugins/>, and
  <https://opencode.ai/docs/config/>, retrieved 2026-12-01.
- General software engineering concepts: stage machines, dependency graphs,
  atomic file replacement, SHA-256 evidence, threat modelling, and test-driven
  development.

## Independence

I did not open, search for, download, or copy any existing implementation of
this concept, its source code, prompts, documentation, examples, or tables. The
command surface, artifact schemas, validation rules, security model, fixtures,
and all skill/agent prompt text were written from the functional plan and the
design decisions below.

The sample application in `tests/fixtures/sample_app/` is a new, minimal pricing
example written for this repository. The e2e editor in
`tests/e2e/fake_agent.py` is deterministic test code, not a model or a copy of
another agent.

The functional plan mixed "Opencode" and "Claude Code" in a few places. At the
owner's direction the plugin target is Opencode. The plan text and all
deliverables use Opencode conventions; no Claude Code files are produced.

## Third-party code

No third-party runtime code is vendored, bundled, or required. The CLI uses the
Python standard library only. Development and build tools are not distributed as
runtime code:

| Tool | Purpose | License |
|---|---|---|
| pytest | test runner | MIT |
| ruff | lint and format | MIT |
| mypy | static type checking | MIT |
| pip | install and build frontend | MIT |
| build | wheel/sdist build frontend | MIT |
| hatchling | PEP 517 build backend | MIT |

The MIT license text in `LICENSE` is the standard template, not code from
another delivery tool.

## Later adaptations

- 2026-12-01: At the owner's direction, adapted selected judgment-heavy prompt
  material from the owner's earlier private implementation: the
  adversarial requirements-review lenses, the security/privacy depth of the
  independent reviewer, the evidence operator procedure, concise
  brief/design/task templates, and the grill coverage and question-discipline
  categories. The text is re-expressed for Specter's contract layer; no
  internal paths, enterprise workflow, or source code from that implementation
  is included. The statements above describe the initial independent build and
  remain historically accurate.

## Decision log

- 2026-12-01: Bootstrapped the repository, package layout, hatchling build
  metadata, Python 3.12 target, version entry points, `.gitignore`, MIT
  `LICENSE`, and this log. Runtime dependencies: none.
- 2026-12-01: Implemented path containment, slug validation, atomic writes,
  configuration defaults, owner-only permissions, and `specter init`.
- 2026-12-01: Implemented the stage machine, approvals, blockage/resume,
  monotonic UTC timestamps, and atomic state persistence.
- 2026-12-01: Implemented `new`, `status`, next-step guidance, brief/design
  validation, task graph validation, and gate commands (`approve`,
  `build start`, `task set`).
- 2026-12-01: Implemented the argv-only runner with timeout/process-group kill,
  output truncation, secret redaction, evidence JSON, and run logs.
- 2026-12-01: Implemented review validation, fresh-command verification,
  failure blocking, and read-only diagnostics.
- 2026-12-01: Implemented the Opencode bundle (nine skills, three subagents) and
  the explicit `install-plugin` command, including conflict protection and
  wheel data inclusion.
- 2026-12-01: Added the deterministic sample app, scripted end-to-end editor,
  positive/negative e2e scenarios, hardening tests, CI matrix, and docs.
- 2026-12-01: Switched development and packaging to `venv` + `pip`
  (`pip install -e ".[dev]"`, `python -m build`) so the project runs and builds
  on Python 3.12 environments such as UBI8. Removed the previous environment
  manager's lockfile; runtime still has no third-party dependencies.
- 2026-12-01: Renamed the distribution, package, console command, Opencode
  skills, and local state directory to Specter (`specter`, `specter-*`,
  `.specter/local/`). Kept a deprecated `deliver` console alias and added
  `specter migrate` for projects that still have `.delivery/` state.
- 2026-12-01: CI now targets Ubuntu/Linux only; Windows is not a supported target.
- 2026-12-01: Wired the hash-chained audit ledger into approvals, handoff, and
  verification (`specter ledger verify`), added the compile/handoff/
  verify-work-order Opencode skills, and added loopback HTTP shape tests for the
  Jira and Confluence adapters.
- 2026-12-01: Added the contract end-to-end suite: both producers (grill and
  compile) feed a file handoff, a scripted red/green executor, and the
  `verify-work-order` gate, including green-only and changed-test failures.
- 2026-12-01: Added the contract-layer commands: deterministic grill sessions
  (`grill start/next/record/check/finalize`), the local-feature spec compiler
  (`compile`), tracker handoff orchestration with file/Jira/Confluence/GitHub
  adapters (`handoff`), and the headless `verify-work-order` gate with red/green
  evidence, test-file hash integrity, secret scanning, and `verification.json`.
- 2026-12-01: Added the work-order v1 contract implementation: loading,
  deterministic structural validation with stable `{code, path, message}`
  findings, secret scanning, canonical spec hashing, artifact containment, the
  `specter work-order validate --path ... --json` command, and schema packaging
  in both wheel and sdist. The contract docs and schema were already present
  from the parallel planning session and were reviewed and reconciled with the
  implementation. The checked-in example validates structurally; artifact hash
  matching is the verifier's separate gate.

- 2026-12-01: Ported selected requirements and review methodology from the
  owner's earlier private implementation at the owner's direction:
  added the read-only `specter-grill-reviewer` subagent and wired it into the
  grill, deepened the independent reviewer's security/privacy checks, added
  `docs/evidence.md`, added brief/design/task templates to the plugin bundle,
  and documented the grill coverage categories and follow-up budget. Bundle
  counts changed to thirteen skills, four agents, and three templates. Added
  the separate `approval.security_privacy_hash`, a recorded adversarial grill
  review bound to both hashes, and a `grill.reviewed` ledger event.

## Local verification

Environment: macOS, CPython 3.12.16, virtual environment created with
`python -m venv`; dependencies installed with pip.

```text
python -m ruff check .             pass
python -m ruff format --check .    pass
python -m mypy src                 pass (34 source files)
python -m pytest                   340 passed
python -m build                    wheel + sdist built
specter work-order validate --path docs/examples/work-order.json --json
                                    []
python -m venv /tmp/specter-wheel-venv
/tmp/specter-wheel-venv/bin/python -m pip install --no-index \
  dist/specter-0.2.0-py3-none-any.whl
/tmp/specter-wheel-venv/bin/specter --version
                                    specter 0.2.0
```

The wheel was also smoke-tested for `init`, `new`, `status`, `install-plugin`,
and `work-order validate`; the bundled thirteen skills, four agents, three
templates, and `specter/schemas/work-order.schema.json` were present in the
built wheel. The sdist contains the schema at
`schemas/work-order.schema.json`.

## Residual verification notes

- The Opencode acceptance was completed on 2026-12-01 with Opencode v2.4.3
  and the free `opencode/deepseek-v4.1-flash-free` model. `opencode debug
  agents` discovered all four bundled agents, and a non-interactive
  `opencode run` loaded the `specter-status` skill, invoked
  `specter status add-discount --json`, and returned the expected draft-stage
  report. The skill was loaded from the installed `.opencode` bundle.
- The GitHub Actions workflow has since run green on Ubuntu for the 0.2.0
  release, including the wheel/sdist build and plugin smoke test.
- The initial implementation was not committed or tagged by the implementing
  agent; release commits and tags were added later at the owner's direction.
