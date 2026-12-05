---
description: Migrate this project's llm-dev archive to the unified-git-state format
allowed-tools: Bash(python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/migrate-archive.py *), run_terminal_command
---

# /llm-dev:migrate-archive

One-shot, reversible migration of the legacy archive format (markdown
`_index.md` + the `## Streams` table in `CURRENT-TODOs.md`) to the
unified-git-state format: per-session `.archive/sessions/<id>/manifest.json`,
per-stream `.archive/streams/<slug>.json`, and a derived `_index.md`.

This migrates the archive *format* only. Splitting the `CURRENT-TODOs.md`
ledger itself into `CURRENT-STATE.md` + `CURRENT-DECISIONS.md` is a separate,
opt-in step: `/llm-dev:migrate-state`.

## What it does

1. Resolves the project's `.archive/` (container or in-place layout).
2. Reads every `### NNN` entry in `_index.md` (authoritative for number,
   ordering, and the `**File**` name) and joins each with its referenced
   transcript JSON to build a manifest. Index entries whose JSON is missing get
   a minimal manifest synthesized from the markdown alone. Migrated manifests
   have `session_id: null` (no historical UUID exists); identity is the
   `conversation_id`.
3. Writes `streams/*.json` from the `## Streams` table, then removes that block
   from `CURRENT-TODOs.md` (prose `## Stream: <slug>` sections are preserved).
4. Regenerates `_index.md` as a derived artifact.
5. **0.28.0 steps** (run even when no legacy `_index.md` exists):
   - Strips stored `claim`/`since` keys from every `streams/*.json` (claims
     now derive from in-progress session manifests).
   - Stops tracking the derived index: if `transcripts/_index.md` is tracked,
     it is `git rm --cached` (the file stays on disk) and `.archive/.gitignore`
     (ignoring it) is created and staged. These are **staged, not committed** —
     commit them yourself, or let the next `/end-session` include them (it also
     does this untracking on its own when it finds a tracked index).

## Safety contract

- **`--dry-run`** writes nothing — it only reports what would change. Always run
  this first and review the report.
- **Idempotent**: re-running is a no-op (existing manifests/streams are left
  untouched). An index entry whose session number already has a manifest
  (including sessions created natively by `/init-session` under
  `<date>-<uuid>` dirs) is skipped, so running it on an already-migrated
  archive only applies the 0.28.0 steps.
- **Reversible**: the migrator only *adds* files plus one `CURRENT-TODOs.md`
  edit, rewrites stream files without legacy claim keys, and stages the
  index untracking. To revert, use `git restore --staged`, `git checkout`, and
  `git clean` on the archive paths.

## Usage

```bash
# Preview (writes nothing):
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/migrate-archive.py --dry-run

# Apply:
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/migrate-archive.py
```

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory above this file's
`commands/` directory (for a Codex migrated skill, three levels above its
`SKILL.md`). Never expand an empty variable or pick a plugin-cache version by
hand.

The handler always exits 0 and prints a JSON report
(`{"ok", "dry_run", "manifests", "manifests_written", "streams",
"claims_stripped", "index_untracked", "warnings"}`; under `--dry-run`,
`claims_stripped` / `index_untracked` say what *would* change).
