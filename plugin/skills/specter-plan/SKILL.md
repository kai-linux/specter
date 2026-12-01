---
name: Specter Plan
description: Draft a design and dependency-aware task list from the brief, validate them, and ask a human for design approval. Use when the feature stage is specified or planned.
---

# Specter Plan

## Purpose

Produce a design that explains how the feature will be built and a task list
that can be implemented and verified one task at a time. No production code is
written in this skill.

## Required inputs

- A feature at stage `specified` or `planned`.
- The validated brief.
- The repository structure and existing tests, read-only.

## Steps

1. Run `specter status <slug> --json`.
2. Read `brief.md` and inspect the relevant source and test layout with
   read-only tools.
3. Dispatch the `planner` subagent with the brief, relevant file paths, and the
   request to propose a design and tasks. The planner must not edit files.
4. Start from `.opencode/templates/specter/design.md` when the plugin is
   installed. Replace its title placeholder and remove its comments, then write
   `.specter/local/features/<slug>/design.md` with exactly these sections:
   `Approach`, `Interfaces`, `Data changes`, `Task breakdown`, `Test strategy`,
   `Rollback`. Name at least one interface or data change.
5. Start from `.opencode/templates/specter/tasks.json` and write
   `.specter/local/features/<slug>/tasks.json` with `schema_version: 1` and at
   least one task. Every task needs a unique `id`, non-empty `title`,
   `status: "todo"`, `depends_on`, and at least one `acceptance` criterion.
   Dependencies must exist and must not form cycles. The templates are a
   starting point; `specter check design` and `specter check plan` are the
   authority.
6. Run `specter check design <slug> --json` and then
   `specter check plan <slug> --json`. Fix every reported issue with the
   developer and re-run. The plan check advances the stage to `planned`.
7. Present the design, task order, test strategy, and rollback plan to the
   human. Ask explicitly: "Approve this design and record the design gate?"
8. Only if the human says yes and gives a name, run
   `specter approve <slug> --gate design --by "<human name>"`. Report the new
   stage and stop. The build gate is handled by the build step.

## Exact CLI calls

```text
specter status <slug> --json
specter check design <slug> --json
specter check plan <slug> --json
specter approve <slug> --gate design --by "<human name>"
```

## Gates

- The design gate is a human approval. Never run the approve command on your
  own initiative or reuse a name without permission.
- Do not write code, start the build, or mark tasks in progress in this skill.

## Stop conditions

- Stop after design approval is recorded, or after presenting the design if the
  human has not approved.
- Stop if the brief is not `specified`; go back to `specter-spec`.
- Stop if the design requires a scope decision the brief does not cover; ask
  the human before expanding the brief or plan.

## Failure handling

- `check design` exit 1 means missing/empty sections, no named interface/data
  change, a weak test strategy, or a placeholder; fix the design.
- `check plan` exit 1 means a task/schema/dependency/cycle problem; fix the task
  list, not the validator.
- Exit 2 usually means the stage is locked or the brief is not validated; report
  it and stop.
