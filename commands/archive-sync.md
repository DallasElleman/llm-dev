---
description: Commit and push the current project's llm-dev archive
allowed-tools: Bash(*), run_terminal_command
---

# Archive Sync

Commit any pending session records in the current project's `.archive` worktree
and best-effort push them to the remote `llm-dev-archive` branch.

Run from anywhere inside an llm-dev container project:

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/archive-sync.py
```

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory above this file's
`commands/` directory (for a Codex migrated skill, three levels above its
`SKILL.md`). Never expand an empty variable or pick a plugin-cache version by
hand.

The handler resolves the container's `.archive` worktree, stages all changes,
commits them, and (if a remote is configured) rebases and pushes. Push failures
are non-fatal — the local commit is durable and pushes on the next sync. If you
are not inside a container project, it reports `{"ok": false}` and does nothing.

**Output keys:** `committed` (bool), `pushed` (bool), `warnings` (list of strings).
A `pushed: false` with a non-empty `warnings` list means the push failed but the
local commit is durable.
