---
name: Specter Init
description: Set up specter in a project and explain the generated working rules. Use when the project has no .specter/local directory or the developer asks to start the specter workflow.
---

# Specter Init

## Purpose

Create the local `.specter/local/` workspace and explain the rules that the
developer and the agent will follow for every feature.

## Required inputs

- The project root (the directory that should own `.specter/local/`).
- A human-readable project name, if the directory name is not suitable.

## Steps

1. Confirm the current directory is the intended project root. If the user
   names another directory, ask them to open that directory first.
2. Check that the CLI is available: run `specter --version`. If it is missing,
   stop and tell the user to install the project with pip in a Python 3.12
   virtual environment (`python -m pip install .` from the specter checkout)
   before continuing.
3. Run `specter init --name "<project name>" --json`.
4. Read `.specter/local/rules.md` and `.specter/local/config.json`.
5. Report the project name, the created files, the configured test and lint
   commands, and the first next step (`specter new ...`).
6. Point out that test, lint, and command limits can be edited in
   `.specter/local/config.json`; never edit it on the user's behalf without asking.

## Exact CLI calls

```text
specter --version
specter init --name "<project name>" --json
```

## Gates

No gate applies to initialization. Do not create a feature or approve anything
in this skill.

## Stop conditions

- Stop after initialization and the rules summary.
- Stop if `.specter/local/` already exists; report what is there instead of
  overwriting it.
- Stop if the user asks about publishing, committing, or pushing; those are out
  of scope for specter.

## Failure handling

- If `init` exits 2, read the error text and report it. A nested project, an
  unwritable directory, or a corrupt existing config must be fixed by the
  human.
- Do not delete `.specter/local/`, rewrite `config.json`, or work around the error.
