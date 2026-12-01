---
name: Specter Spec
description: Write a brief with the developer, validate it deterministically, and advance the feature to specified. Use when the feature stage is draft.
---

# Specter Spec

## Purpose

Turn a feature idea into a short, testable brief. The developer supplies the
requirements; the agent organizes them and validates structure.

## Required inputs

- Feature slug and title.
- The problem being solved.
- At least one goal and one non-goal.
- At least one acceptance criterion written as
  `Given <context>, when <action>, then <observable result>`.
- Constraints and risks, even if the answer is "none".

## Steps

1. Run `specter status <slug> --json` and confirm the stage is `draft` (or
   `specified` when revising).
2. Read `.specter/local/features/<slug>/brief.md`.
3. Ask the developer for missing facts. Ask focused questions; do not invent
   goals, acceptance criteria, constraints, or risks.
4. Start from `.opencode/templates/specter/brief.md` when the plugin is
   installed. It carries the same sections with guidance and a title
   placeholder; replace the placeholder and remove its comments when you fill
   it in. Write the brief with exactly these sections, each heading once:
   `Problem`, `Goals`, `Non-goals`, `Acceptance criteria`, `Constraints`,
   `Risks`. The validator, not the template, is authoritative.
5. Make criteria observable. Avoid vague words such as "fast" or "works well"
   unless the brief defines a measurable threshold.
6. Run `specter check brief <slug> --json`.
7. If `ok` is false, read each issue, fix the brief with the developer, and run
   the check again. Do not edit state or claim success without a passing check.

## Exact CLI calls

```text
specter status <slug> --json
specter check brief <slug> --json
```

## Gates

The brief check is deterministic, not a human gate. Do not approve the design
or build in this skill.

## Stop conditions

- Stop when the brief check passes and the stage becomes `specified`.
- Stop when a required fact is unknown; ask the human rather than guessing.
- Stop if the developer asks to skip the acceptance criteria; explain that
  validation will fail and the task cannot be marked done later.

## Failure handling

- Exit 1 means the brief is structurally invalid; fix the listed issues.
- Exit 2 means a usage/config/state problem; report it and stop.
- Do not weaken the validator, edit `.specter/local/state.json`, or mark tasks done
  to compensate for a weak brief.
