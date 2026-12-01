# Provenance

- Date: 2026-12-01
- Implementer: DeepSeek Harness agent (lead), working for Kai
- Project: Specter, a local feature-delivery CLI and Opencode
  skill/agent bundle
- Independent implementation of the functional plan for the initial build,
  retained in Git history as design provenance. No existing implementation of
  this concept was opened, searched for, or copied.

## Sources

- The functional implementation plan for the initial build (retained in Git
  history).
- Public Python 3.12 documentation for `argparse`, `subprocess`, `pathlib`,
  `dataclasses`, `json`, `hashlib`, `datetime`, `importlib.resources`, and the
  `unittest`/`pytest` ecosystem.
- Public pytest documentation.
- Public Opencode V2 documentation, used only for the plugin integration format:
  [skills](https://opencode.ai/docs/skills/),
  [agents](https://opencode.ai/docs/agents/),
  [commands](https://opencode.ai/docs/commands/),
  [plugins](https://opencode.ai/docs/plugins/),
  [plugin build parts](https://opencode.ai/docs/build/plugins/), and
  [configuration](https://opencode.ai/docs/config/), retrieved 2026-12-01.
- General software engineering concepts: dependency graphs, stage machines,
  atomic file replacement, SHA-256 evidence, threat modelling, and test-driven
  development.

## Independence statement

I did not copy source code, prompts, documentation, examples, tables, or output
formats from any existing similar tool. The command surface, artifact schemas,
validation rules, security model, test fixtures, and all skill/agent prompt text
were written from the functional plan and the design decisions below. The
sample application under `tests/fixtures/sample_app/` is a new, minimal pricing
example written for this repository.

The functional plan originally mixed "Opencode" and "Claude Code" in a few
places. At the owner's direction the plugin target is Opencode; the plan text
and deliverables were updated to Opencode conventions. No Claude Code files are
produced.

## Later adaptations

- 2026-12-01: At the owner's direction, adapted selected prompt material from
  the owner's earlier private implementation for adversarial
  requirements review, security/privacy review depth, evidence operations,
  templates, and grill question discipline. The text is re-expressed for
  Specter; no source code or internal paths from that implementation are
  included.

## Third-party code

No third-party runtime code is vendored, bundled, or required. The CLI uses the
Python standard library only. Development and build tools are not distributed
as runtime code:

| Tool | Purpose | License |
|---|---|---|
| pytest | test runner | MIT |
| ruff | lint and format | MIT |
| mypy | static type checking | MIT |
| pip | install and build frontend | MIT |
| build | wheel/sdist build frontend | MIT |
| hatchling | PEP 517 build backend | MIT |

The MIT license text in `LICENSE` is the standard license template, not code
from another delivery tool.

## Implementation log

- 2026-12-01: Bootstrapped the repository, `pyproject.toml` (hatchling, Python
  3.12, no runtime dependencies), `src/specter` layout, version entry points,
  `.gitignore`, MIT `LICENSE`, and this provenance log. Local checks: pytest,
  ruff, mypy.
- 2026-12-01: Implemented path containment, slug validation, atomic writes,
  configuration defaults, and `specter init`. Verified owner-only POSIX modes.
- 2026-12-01: Implemented the stage machine, approvals, blockage/resume,
  monotonic UTC timestamps, and atomic state persistence.
- 2026-12-01: Implemented `new`, `status`, next-step guidance, brief/design
  validation, task graph validation, and the gate commands (`approve`,
  `build start`, `task set`).
- 2026-12-01: Implemented the argv-only runner with timeout/process-group kill,
  output truncation, secret redaction, evidence JSON, and run logs.
- 2026-12-01: Implemented independent review validation, fresh-command
  verification, failure blocking, and read-only diagnostics.
- 2026-12-01: Implemented the Opencode bundle (nine skills, three subagents) and
  the explicit `install-plugin` command, with conflict protection and wheel data
  inclusion.
- 2026-12-01: Added the deterministic sample application, scripted end-to-end
  agent, positive and negative e2e scenarios, hardening tests, CI matrix, and
  documentation.
- 2026-12-01: Switched the development, install, and release workflow to
  `venv` + `pip` so it works on Python 3.12 environments such as UBI8. Removed
  the previous environment manager's lockfile; runtime dependencies remain zero.
- 2026-12-01: Renamed the distribution, package, command, Opencode skills, and
  local state directory to Specter (`specter`, `specter-*`, `.specter/local/`),
  keeping a deprecated `deliver` console alias and adding `specter migrate`.
- 2026-12-01: Wired a hash-chained audit ledger into approvals, handoff, and
  verification; added the remaining contract Opencode skills and loopback HTTP
  tests for Jira/Confluence.
- 2026-12-01: Added a fake-tracker, fake-agent end-to-end suite for the
  grill/compile -> handoff -> verify-work-order contract path.
- 2026-12-01: Added the contract-layer CLI: `grill`, `compile`, `handoff`, and
  `verify-work-order`, with dry-run tracker adapters and red/green evidence checks.
- 2026-12-01: Added the work-order v1 loader, deterministic validator, canonical
  spec hash helpers, artifact containment, and the `work-order validate` CLI.
  The contract docs/schema from the parallel planning session were reviewed and
  reconciled with this implementation. The JSON schema ships in the wheel and
  sdist; validation of the checked-in example is structural, while the verifier
  checks the approved hash against artifact contents.
- 2026-12-01: Added the `specter-grill` Opencode skill, adapted with attribution
  from Matt Pocock's MIT-licensed `grilling` skill. Added an independent
  hash-chained audit ledger (concept reference: AI-DLC Lean, MIT-0) and
  independent file/Jira/Confluence/code-host handoff adapters. No upstream
  source code was vendored; licenses and notices are in
  `plugin/THIRD_PARTY_NOTICES.md`.

- 2026-12-01: Ported selected requirements and review methodology from the
  owner's earlier private implementation at the owner's direction:
  `specter-grill-reviewer`, deeper reviewer security/privacy checks,
  `docs/evidence.md`, plugin templates, and grill coverage discipline. Bundle
  counts are now thirteen skills, four agents, and three templates. Added the
  separate `approval.security_privacy_hash`, a recorded adversarial grill
  review bound to both hashes, and a `grill.reviewed` ledger event.

## Verification on the implementation machine

Local environment: macOS, CPython 3.12.16, virtual environment created with
`python -m venv` and dependencies installed with pip. The following commands
were used repeatedly and at the end of the work:

```text
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest
python -m build
```

The exact final counts and packaging outputs are recorded in the release
checklist and the final report. CI is configured for Ubuntu (the target platform)
on Python 3.12; cross-OS execution is delegated to that workflow rather than
being claimed from a single local run.
