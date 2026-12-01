# Third-party notices

Specter contains one adapted third-party skill and derives concepts from public
projects. No third-party framework is vendored wholesale.

## Matt Pocock `grilling` skill

- Source: <https://github.com/mattpocock/skills>
- License: MIT
- Copyright: Copyright (c) 2026 Matt Pocock
- Used in: `plugin/skills/specter-grill/SKILL.md`
- Changes: rewritten for Specter's CLI, deterministic question state,
  acceptance-criteria validation, and owner approval hashes. The interview
  method (rounds, frontier, design tree) is retained.
- Full license: [`licenses/mattpocock-skills-MIT.txt`](licenses/mattpocock-skills-MIT.txt)

## AI-DLC Lean

- Source: <https://github.com/aws-samples/sample-aidlc-lean>
- License: MIT-0
- Used as: concept reference for hash-chained audit, human approval gates, and
  verify-before-commit. The ledger in `src/specter/ledger.py` is an independent
  implementation; no source code was copied.
- Note: MIT-0 requires no attribution. This notice is informational.

## OpenSpec

- Source: <https://github.com/Fission-AI/OpenSpec>
- License: MIT
- Used as: workflow reference for explore/propose/apply/verify and the
  proposal/specs/design/tasks artifact shape. No source code was copied.

## GitHub Spec Kit

- Source: <https://github.com/github/spec-kit>
- License: MIT
- Used as: reference for a Python spec CLI, extensions, and converge-style
  verification. No source code was copied.

## specs.md

- Source: <https://github.com/fabriqaai/specs.md>
- License: MIT
- Used as: methodology comparison (Simple Flow, AI-DLC). No source code was
  copied.

## agent-os

- Source: <https://github.com/kai-linux/agent-os>
- License: MIT
- Used as: execution-layer contract reference. No source code was copied into
  Specter; the execution layer is a separate repository.

## Artifex

- Source: <https://www.npmjs.com/package/@avantmedia/af>
- License: MIT (npm metadata)
- Used as: reference for Jira/Confluence/Bitbucket CLI operations. The GitHub
  source link returned 404 when checked, so no code was copied. Specter's
  handoff adapters are independent implementations.

## Owner-provided methodology

- The owner's earlier private implementation: used with the owner's explicit
  direction on 2026-12-01 to adapt selected requirements-review,
  security/privacy-review, evidence, and template material. The adapted text is
  re-expressed for Specter's contract layer; no source code is vendored, and
  internal paths and enterprise workflows are not included.

## Not used

- BMAD-METHOD and task-master: license metadata reported `NOASSERTION`;
  not copied.

## License compliance

- MIT: retain the copyright and permission text in copies or substantial
  portions.
- MIT-0: no attribution required; provided “as is”.
- No upstream code is relicensed. Specter's own code remains MIT.
