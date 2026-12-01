---
name: Specter New
description: Create a new specter feature from a short title and slug. Use when the developer wants to start a feature under the specter workflow.
---

# Specter New

## Purpose

Create one feature workspace with a starter brief, design, task list, and
state. Do not invent the brief content here.

## Required inputs

- A lowercase slug that matches `^[a-z0-9][a-z0-9-]{0,63}$`.
- A short title.
- A human confirmation of both, because the slug becomes a directory name.

## Steps

1. Run `specter status --json` to see existing features, if any.
2. Propose a slug and title. Ask the human to confirm them when either is
   ambiguous. Never derive a slug from sensitive data.
3. Run `specter new <slug> --title "<title>" --json`.
4. Run `specter status <slug> --json` and read the `next` object.
5. Open `.specter/local/features/<slug>/brief.md` and list the sections that need
   content.
6. Hand off to the `specter-spec` skill for the brief. Stop after creation; do
   not fill in requirements on the developer's behalf.

## Exact CLI calls

```text
specter status --json
specter new <slug> --title "<title>" --json
specter status <slug> --json
```

## Gates

No gate applies to feature creation. Do not approve the design or build, and do
not start the build.

## Stop conditions

- Stop if the feature already exists. Ask the human to choose another slug.
- Stop if the title or slug is rejected (exit 2).
- Stop after the feature folder and starter files are created.

## Failure handling

- If `new` exits 2, report the exact error and ask for a valid slug/title.
- If the human does not want to write a brief, explain that `check brief` will
  fail until the brief is real; do not bypass validation.
