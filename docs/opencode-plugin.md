# Opencode plugin

The Opencode bundle turns the `specter` CLI into a guided workflow inside
[Opencode](https://opencode.ai). It contains thirteen skills, four subagents,
and three starting templates.
There is no separate TypeScript plugin: the CLI is an external process, and
Opencode discovers Markdown skills and agents in `.opencode/`.

## Requirements

- `specter` installed and on `PATH`. From a source checkout, create a virtual
  environment and install with pip:
  `python3.12 -m venv .venv && . .venv/bin/activate && python -m pip install .`
  You can also install the built wheel with
  `python -m pip install dist/specter-0.2.0-py3-none-any.whl`.
- Opencode V2. The bundle was written against the public V2 documentation for
  [skills](https://opencode.ai/docs/skills/),
  [agents](https://opencode.ai/docs/agents/),
  [commands](https://opencode.ai/docs/commands/), and
  [plugins](https://opencode.ai/docs/plugins/), retrieved 2026-12-01.
- Python 3.12 or newer for the CLI.

## Install

From the project root:

```bash
specter init
specter install-plugin
```

The installer copies:

```text
.opencode/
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
    specter-grill/SKILL.md
    specter-compile/SKILL.md
    specter-handoff/SKILL.md
    specter-verify-work-order/SKILL.md
  agents/
    planner.md
    builder.md
    reviewer.md
    specter-grill-reviewer.md
  templates/
    specter/
      brief.md
      design.md
      tasks.json
```

It never edits `opencode.json`. It refuses to overwrite existing files unless
you pass `--force`; existing customisations are therefore safe by default. The
templates are starting points for `specter-spec` and `specter-plan`; the CLI
validators remain authoritative. `--target DIR` installs into another project
root.

Restart Opencode (or reload its configuration) after installing. Skills and
agents under `.opencode/` are discovered automatically; no `plugins` entry is
needed.

## Invocation

Ask Opencode to use a skill by ID, for example:

```text
Use the specter-next skill for add-discount.
```

The explicit mention form is `@specter-init`, `@specter-spec`, and so on; exact
prompt syntax can vary by Opencode version and keymap. The skill IDs are
lowercase kebab-case:

| ID | Role |
|---|---|
| `specter-init` | Set up `.specter/local/` and explain the rules |
| `specter-new` | Create a feature from a slug and title |
| `specter-next` | Run exactly one next step, then stop |
| `specter-status` | Read-only status report |
| `specter-spec` | Write and validate the brief |
| `specter-plan` | Draft design/tasks and request design approval |
| `specter-build` | Implement one approved task with red/green evidence |
| `specter-verify` | Dispatch the reviewer and run verification |
| `specter-fix` | Up to three targeted repairs after failed verification |
| `specter-grill` | Interview the intent owner, record the adversarial review, and produce an approved work order |
| `specter-compile` | Compile an approved local feature into a work order |
| `specter-handoff` | Dry-run and execute a tracker handoff |
| `specter-verify-work-order` | Run the headless post-run gate and report findings |

The four agents are subagents: `planner` (read-only design proposal),
`builder` (one task, tests first), `reviewer` (independent, read-only except
`review.json`), and `specter-grill-reviewer` (adversarial, fully read-only
requirements review). They inherit the session model unless you configure one.
`specter-grill` dispatches `specter-grill-reviewer`; you normally do not
invoke it directly.

## Smoke test in a fresh project

1. In a Git-backed project, install the CLI and run:

   ```bash
   specter init --name "My project"
   specter install-plugin
   ```

2. Start Opencode in that directory. Ask it to use `specter-init`; confirm it
   reads `.specter/local/rules.md` and proposes creating a feature.
3. Ask for `specter-new` with a small slug and title, for example
   `add-discount` / "Add percentage discount". Confirm it does not invent the
   brief.
4. Use `specter-spec` to write `brief.md` with you. Confirm the brief check
   fails on an empty section and passes only when a Given/When/Then criterion
   exists.
5. Use `specter-plan` to draft `design.md` and `tasks.json`. Confirm it asks you
   before running `specter approve ... --gate design`.
6. Approve the build gate yourself, then use `specter-build`. Confirm the agent
   records a red run before implementing and a green run before marking the task
   done.
7. Use `specter-verify`. Confirm the reviewer writes `review.json` and that
   `specter verify` runs the test and lint commands fresh.
8. Confirm the CLI refused both an illegal transition and a missing approval:

   ```bash
   # Before design approval, this must exit 2:
   specter approve add-discount --gate build --by "$USER"
   # On an approved feature that is not built, this must exit 2:
   specter verify add-discount
   ```

9. Inspect `specter status add-discount --json` and the files under
   `.specter/local/features/add-discount/evidence/`.

## Agent permissions

The bundled agents use Opencode's ordered permission lists:

- `planner`: edit/shell/web/subagent denied, so it can only read.
- `builder`: can edit and run tests, but not use web tools or launch subagents.
- `reviewer`: shell/web/subagent denied; edit is denied except paths ending in
  `review.json`. It is instructed to change only the feature review file.
- `specter-grill-reviewer`: edit/shell/web/subagent denied. It only reads the
  grill session and the repository context, and it never approves a hash.

Permissions are a safety net, not a guarantee that a model follows its prompt.
The CLI still enforces every gate, task rule, review schema, and verification
check. Never approve a gate because an agent asked you to; read the artifact
first.

## Global install

The installer is project-local. To use the bundle in every project, copy the
files from `plugin/skills` and `plugin/agents` into your Opencode global
configuration:

```text
~/.config/opencode/skills/specter-*/
~/.config/opencode/agents/planner.md
~/.config/opencode/agents/builder.md
~/.config/opencode/agents/reviewer.md
~/.config/opencode/agents/specter-grill-reviewer.md
~/.config/opencode/templates/specter/
```

Global precedence follows Opencode's documentation; a project-local copy
overrides it. `specter` itself must still be on `PATH`.

## Troubleshooting

- **Skill not listed:** confirm the file is at
  `.opencode/skills/<id>/SKILL.md` exactly, restart Opencode, and check that the
  skill has a `description` in its frontmatter.
- **Agent missing:** confirm `.opencode/agents/<name>.md` and that `mode:
  subagent` is present.
- **`specter: command not found`:** the CLI is not on the PATH used by Opencode.
  Install it and restart the editor/terminal.
- **Reviewer cannot write:** its edit permission is limited to `review.json`.
  Have the reviewer return the JSON to the parent skill instead, then write the
  file yourself.
- **Install refused:** local files differ from the bundle. Review them, then use
  `specter install-plugin --force` only if replacement is intended.

## Uninstall

Remove `.opencode/skills/specter-*`, the four agent files, and
`.opencode/templates/specter/`. Delete `.specter/local/` only if you also want to
discard all feature state and evidence. The installer does not delete anything.
