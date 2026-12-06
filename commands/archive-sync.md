---
description: Commit named archive paths (or just push) for the current project's llm-dev archive
allowed-tools: Bash(*), run_terminal_command
---

# Archive Sync

Commit **exactly the archive paths you name**, then best-effort push. With no
paths it commits nothing and only pushes archive commits that haven't been
pushed yet (e.g. after an earlier push failure).

Run from anywhere inside an llm-dev project (container or in-place layout):

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/archive-sync.py [PATH ...]
```

- **PATH** — a file or directory inside the project's `.archive/`: absolute,
  relative to your current directory, or archive-relative as manifests record it
  (e.g. `session-handoff/…md`). Typical uses: a cycle iteration dir, or a handoff
  you amended after `/end-session`. A path outside the archive, the archive
  root, or a top-level archive directory every session shares (`sessions/`,
  `transcripts/`, …) is refused and nothing is committed. Name files, or a
  deeper directory such as one session's folder or a cycle iteration.
- While a merge, cherry-pick, revert or rebase is in progress in that repo, it
  refuses to commit. Finish or abort the operation first.
- Only the named paths go into the commit. Anything else you have staged stays
  staged and out of it, and other sessions' in-progress records are never
  swept in. Name what you mean to commit; there is no "commit everything".

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory above this file's
`commands/` directory (for a Codex migrated skill, three levels above its
`SKILL.md`). Never expand an empty variable or pick a plugin-cache version by
hand.

The handler resolves the project's archive, commits the named paths, and pushes
if the branch is ahead of its upstream:

- **Container layout:** commits in the `.archive` worktree (`llm-dev-archive`
  branch), then `pull --rebase` and push.
- **In-place layout:** commits on your current branch, then a plain push (no
  rebase of your branch).

Push failures are non-fatal: the local commit is durable and pushes on the next
sync. If no llm-dev archive is found, or a path is outside it, it reports
`{"ok": false, "error": ...}` and commits nothing. It always exits 0.

**Output keys:** `ok`, `archive`, `paths` (archive-relative), `committed` (bool),
`pushed` (bool), `warnings` (list of strings); on a refusal, `error` and
`rejected`. A `pushed: false` with a non-empty `warnings` list means the push failed
but the local commit is durable.
