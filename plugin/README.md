# Specter Opencode bundle

This directory is the source of the Opencode skills and agents that
`specter install-plugin` copies into a project's `.opencode/` directory.

- Thirteen skills live in `skills/<id>/SKILL.md`.
- Three subagents live in `agents/`.
- No TypeScript plugin is needed: the `specter` CLI is the executable layer, and
  Opencode discovers Markdown skills/agents directly.

Install with:

```bash
specter install-plugin
```

The installer refuses to overwrite files unless `--force` is passed. See
[../docs/opencode-plugin.md](../docs/opencode-plugin.md) for discovery,
invocation, permissions, a smoke test, and uninstall instructions.

The skills never approve gates, commit, or push. The CLI enforces the stage
machine, approvals, task evidence, review, and verification independently of
the prompts.
