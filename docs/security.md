# Security guide

This is the operational companion to [SECURITY.md](../SECURITY.md). It explains
how to run `specter` safely and what the tool can and cannot protect.

## Trust model in one paragraph

`specter` assumes the developer and the repository owner trust each other and
share an operating-system account. It defends against an over-eager agent,
accidental gate skipping, accidental secret capture, path tricks in artifacts,
and stale evidence. It does not defend against a malicious local user, a
malicious test command, a compromised interpreter, or a forged Git history.
Approvals and evidence are local files, not signed certificates.

## What the CLI will not do

- Contact a network service, model provider, or package registry, except the
  explicit tracker adapter used by `specter handoff --execute` (dry-run by
  default).
- Run git, commit, push, open a pull request, or merge.
- Approve a gate on its own.
- Execute a command through a shell.
- Write outside `.specter/local/`, `.specter/orders/`, `.specter/grill/`, the
  `--evidence-out` file, or the explicit `install-plugin` write to `.opencode/`.
- Treat old evidence as proof for a new verification.

## Secret handling

Command output and logs pass through a best-effort detector for:

- AWS access keys;
- GitHub, GitLab-style, Slack, and Stripe tokens;
- JSON Web Tokens and bearer tokens;
- PEM private-key blocks;
- database URLs with embedded credentials;
- high-entropy assignments to names such as `*_KEY`, `*_TOKEN`,
  `*_SECRET`, and `*_PASSWORD`.

Matches are replaced with `[REDACTED:<kind>]` before the log and evidence are
written. `verify` scans feature artifacts with the same detector and blocks on
a match. Error messages identify the file and line, not the value.

Limitations:

- A custom token format may not be recognised.
- A secret split across lines or encoded/base64-wrapped may not be recognised.
- A command can deliberately print environment variables; the CLI does not
  prevent that. Prefer scripts that read from the environment and print only
  non-sensitive results.
- Redaction is not encryption. Never place a real secret in a brief, design,
  task title, review message, commit message, or command argument.

If a secret is exposed, rotate it first. Then remove it from all artifacts,
unblock the feature if needed, and re-run verification.

## Command execution

`specter run` and `specter verify` execute commands from
`.specter/local/config.json` or the supplied argv list. Treat those commands as code:

- Review changes to `.specter/local/config.json` like changes to CI configuration.
- Do not let an agent add arbitrary commands without a human review.
- Commands inherit the current environment so they can use virtualenvs and
  credentials. The CLI does not write the environment to logs.
- A timeout kills the whole process group on POSIX and uses `taskkill /T` on
  Windows. Long-running children that detach themselves may survive; avoid
  commands that daemonise.
- `--cwd` must resolve inside the project root.

## Path and filesystem protections

- Feature slugs are restricted to lowercase letters, digits, and inner
  hyphens; traversal strings are rejected before any file operation.
- Feature paths must resolve under the project root and the feature directory.
- Symlinked feature directories and escaping artifact symlinks are rejected.
- `state.json`, `tasks.json`, `review.json`, and `config.json` may not be
  symlinks.
- Files with multiple hard links are rejected for state/evidence handling;
  `verify` also rejects them in feature artifacts.
- Generated files are owner-only on POSIX (`0700` directories, `0600` files).
  Windows ACLs follow the project directory; the CLI does not audit them.
- Atomic writes use a temporary file in the target directory, `fsync`, and
  `os.replace`. A crash leaves the previous document intact.

## Gate integrity

The CLI enforces:

- design approval only from `planned`;
- build approval only after design approval;
- `build start` only after build approval;
- task start only when dependencies are done;
- task done only with a later passing test run;
- verification only from `built` (or a complete `building`), with both
  approvals, no blockers, fresh green commands, contained paths, and no secret
  matches;
- failure blocks the feature with a reason; resuming requires an explicit
  unblock reason.

These are guardrails for automation, not tamper-proof audit. Anyone with write
access to `.specter/local/` can edit state or evidence. If you need cryptographic
assurance, sign the repository or the evidence records in addition to using
`specter`.

## Opencode plugin

The plugin bundle contains Markdown skills and agent prompts. It does not run
code and does not expand the CLI's permissions. The reviewer is instructed to
write only `review.json`; the CLI still validates the file and blocks on
blocker findings. A model can ignore instructions, so keep the CLI gates as the
authority and review agent-generated changes.

Install with `specter install-plugin`. The installer refuses to overwrite
customised files without `--force`; inspect the bundle before forcing. Remove
`.opencode/skills/specter-*` and `.opencode/agents/{planner,builder,reviewer}.md`
to uninstall; the CLI does not delete them for you.

## Reporting

Report vulnerabilities privately to the repository owner. Do not include real
credentials, personal data, or customer information in an issue.
