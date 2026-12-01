# Security

`specter` is a local developer tool. It does not provide a security boundary
against a malicious user who already has the same operating-system account.
This document describes what it does defend against, what it does not, and how
to use it safely.

## Threat model

### In scope

- A coding agent that is helpful but over-eager: it should not be able to skip a
  human approval, mark a task done without evidence, or turn a failed check into
  a pass.
- Accidentally committing credentials into feature artifacts or command logs.
- A crafted feature slug, artifact path, symlink, or hard link escaping
  `.specter/local/`.
- A command configured by the user being misread as a shell string.
- Confusing stale evidence with fresh verification.
- Oversized command output filling the artifacts directory.
- World-readable local state on shared machines.

### Out of scope

- A malicious local user with the same account. They can edit `.specter/local/`,
  rewrite evidence, change the CLI, or approve their own gates.
- The commands you configure. `specter` executes them by design; a malicious
  test command or build script is outside the tool's control.
- A compromised Python interpreter, package index, terminal, editor, or model
  provider.
- Git history, commits, pushes, and CI. `specter` never runs git.
- Cryptographic non-repudiation. Approvals are local JSON records, not signed
  attestations.
- Perfect secret detection. Redaction is a best-effort safety net, not a secret
  manager.

## Boundaries

- **Local by default.** The CLI has no telemetry, database, or model calls. The
  only network code is in the Jira, Confluence, and GitHub tracker adapters used
  by `specter handoff --execute`; `handoff` is a dry run unless `--execute` is
  passed. Credentials come from the environment and are never written to disk,
  payloads, or error messages.
- **Write containment.** Local-workflow commands write inside `.specter/local/`.
  The contract layer writes under `.specter/orders/` and `.specter/grill/`; the
  explicit `specter install-plugin` command writes under `.opencode/`; and
  `handoff` writes `handoff.json`/`issue.md` next to the order (or `--out`).
  `verify-work-order` writes only its `--evidence-out` file.
- **No shell.** Commands are argv lists executed with `subprocess` and no
  `shell=True`. Characters such as `;`, `&&`, `|`, `$`, quotes, and backticks
  are ordinary argument bytes.
- **No autonomous publishing.** The CLI never commits, pushes, opens pull
  requests, or merges.
- **No autonomous approvals.** Design and build gates require an explicit
  `specter approve` command with a human name. The bundled skills instruct
  agents to ask first.

## Path handling

- Slugs must match `^[a-z0-9][a-z0-9-]{0,63}$`; NUL, `/`, `\`, `..`, leading
  `-`, and absolute-path tricks are rejected.
- Every feature path is resolved with `Path.resolve()` and must remain inside
  the project root and the feature directory.
- A symlinked feature directory is rejected. Artifact symlinks that resolve
  outside the feature directory are rejected. State-bearing files
  (`state.json`, `tasks.json`, `review.json`, `config.json`) must not be
  symlinks.
- State-bearing files with multiple hard links are rejected; atomic writes
  replace a directory entry rather than writing through it.
- `verify` re-checks all artifact paths and symlink targets before running
  commands.

## State and approvals

- The stage machine accepts only the transitions in
  [docs/architecture.md](docs/architecture.md); shortcuts exit with code 2.
- A task cannot move to `in_progress` until its dependencies are `done`.
- A task cannot move to `done` without a passing test run finished after the
  task started.
- Verification requires both approvals, all tasks done, valid tasks, a valid
  blocker-free review, fresh green test/lint runs, contained paths, and no
  recognised secret pattern.
- A failed verification blocks the feature and records the reason. Resuming
  requires `specter unblock` with a reason.
- Gate records are readable JSON. They are guardrails against accidental or
  automated approval, not signed proof of a human decision.

## Commands and evidence

- Commands are executed in the project root (or a contained `--cwd`) with a
  timeout; on timeout the whole process group is killed.
- stdout/stderr are captured, truncated at `max_output_bytes`, and scanned for
  common secret patterns before they are written.
- Evidence records include the argv, exit code, duration, timestamps, output
  hashes, and hashes of the core artifacts. Logs are a separate copy of the
  captured, redacted output.
- Redaction covers common provider tokens, private keys, JWTs, database URLs
  with credentials, bearer tokens, and high-entropy `*_KEY`/`*_TOKEN` style
  assignments. It can miss custom or partial secrets; do not put secrets in
  briefs, designs, task titles, review messages, or commands.
- `verify` scans feature artifacts for the same patterns and fails on a match.
  Error messages report the pattern kind and location, never the value.
- The CLI never writes environment variables to logs. A command you run may
  print them; avoid running such commands and prefer referencing secrets from
  the environment inside scripts.

## Filesystem permissions

On POSIX systems, `.specter/local/`, `.opencode/` destinations, and feature
directories are created with mode `0700`; generated files use `0600`. Windows
ACLs are inherited from the project and are not audited by `specter`. Run
`specter doctor` to see permission warnings.

## Secret leakage response

If a secret is written into an artifact, command log, or review:

1. Assume it is compromised and rotate it at the provider.
2. Remove it from the artifact, log, and any evidence record.
3. Re-run `specter verify` after unblocking if the feature was blocked.
4. Check `specter doctor` and inspect the repository before committing.

Do not rely on `specter`'s redaction to make a real secret safe to store.

## Opencode plugin

The plugin is a bundle of Markdown skills and agents. It is not code and grants
no additional permissions to the CLI. The reviewer agent is instructed to write
only `review.json`; the CLI still enforces the review schema and blocker rule.
The builder agent can edit source, but the CLI's gates, evidence requirements,
and verification checks still apply. Install only skills and agents you have
reviewed. `specter install-plugin` refuses to overwrite local customisations
without `--force`.

## Reporting

For a security issue in this project, contact the repository owner privately.
Do not open a public issue containing a real credential or exploit detail.
