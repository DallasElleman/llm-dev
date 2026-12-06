---
description: Split this project's CURRENT-TODOs.md into CURRENT-STATE.md + CURRENT-DECISIONS.md (scaffold + check)
argument-hint: [--scaffold] [--check] [--dry-run] [--project-path PATH]
allowed-tools: Bash(*), run_terminal_command, Read, read_file, Write, search_replace
---

# /llm-dev:migrate-state

Opt-in, model-driven migration from the legacy `CURRENT-TODOs.md` ledger to the
living-docs layout that `/end-session` enforces:

- **`CURRENT-STATE.md`** — read in full every session: Direction (3–5 goals),
  State (snapshot, rewritten each session), Pending (action — owner/gate —
  pointer; delete when done, never tick), optional Parked.
- **`CURRENT-DECISIONS.md`** — decisions in force only: one `D-<n>` entry per
  decision (date, one-line decision, one-line why, a link).
- **`.archive/decisions-superseded.md`** — append-only, never loaded by
  default: superseded (`superseded by D-NN`) and retired (`retired: enforced
  by <X>`) decisions.

History stays where it already lives: `.archive/CHANGELOG.md`, the handoffs,
the superseded-decisions archive, and git. Once `CURRENT-STATE.md` exists, the
project is **migrated** and `/end-session` checks both files (see
`end-session.md` → **State Check**).

The ledger's content is free-form, so **you** do the split; the handler only
scaffolds the files and checks the result. This is separate from
`/llm-dev:migrate-archive` (archive *format*, automatic).

## Handler

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/migrate-state.py --scaffold [--dry-run] [--project-path PATH]
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/migrate-state.py --check [--project-path PATH]
```

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory above this file's
`commands/` directory (for a Codex migrated skill, three levels above its
`SKILL.md`). Never expand an empty variable or pick a plugin-cache version by
hand.

- `--scaffold` creates whichever of `CURRENT-STATE.md`,
  `CURRENT-DECISIONS.md` (at the root of the working tree you edit) and
  `.archive/decisions-superseded.md` are missing, from the project template.
  It **never overwrites**; the report lists `created`, `existing`, `skipped`.
  `--dry-run` reports without writing.
- `--check` (the default with no flag) runs the same state check
  `/end-session` runs and reports `ok`, `mode` (`migrated` / `legacy` /
  `none`), `legacy_present`, `offences` (`file`, `line`, `rule`, `detail`,
  `text`), `budgets`, and `notices`.

The handler always exits 0 and prints JSON (`{"ok": false, "error": ...}` on
an internal error).

## Procedure (verbatim-move approach)

Move text, don't rewrite it from memory: every line of the old ledger ends up
in exactly one destination, so nothing is silently lost.

1. Run `--check` to see the starting point, then `--scaffold`.
2. Read `CURRENT-TODOs.md` in full. Classify each block:
   - **Open tasks** → `CURRENT-STATE.md` **Pending** (one line each: action —
     owner/gate — pointer; drop ticked/finished items — they are history).
     Someday/maybe → **Parked**.
   - **Current state** (version, deployed, in progress, risks) →
     `CURRENT-STATE.md` **State**, condensed to a snapshot. Goals →
     **Direction**.
   - **Decisions still in force** → `CURRENT-DECISIONS.md`, one `D-<n>` entry
     each, condensed to one-line decision + one-line why, linking back to
     where the detail lives (issue, handoff, design doc, or the history file
     below). Admit an entry only if a new agent would plausibly do the
     opposite without it; how-to-work rules belong in `CLAUDE.md`.
   - **Superseded / retired decisions** → append to
     `.archive/decisions-superseded.md` with the marker and date.
   - **Shipped logs, session history, everything else** → move **verbatim**
     to `.archive/todos-history-<YYYYMMDD>.md` (append-only, never loaded by
     default).
3. Delete `CURRENT-TODOs.md` (git keeps it; the history file holds its
   content).
4. Run `--check` and fix every offence (ticked boxes, `DONE`/`COMPLETE`
   headings, files or entries over budget) until `ok` is `true`.
5. Update references to `CURRENT-TODOs.md` in `CLAUDE.md` / `AGENTS.md` /
   `README.md` to point at the two new files.
6. Commit the product files (`CURRENT-STATE.md`, `CURRENT-DECISIONS.md`, the
   doc updates, the deletion) with your work, and the archive files
   (`decisions-superseded.md`, `todos-history-*.md`) in the archive with
   `/llm-dev:archive-sync <those paths>` (it commits only the paths named).

After migration, keep the docs up to date with `/llm-dev:ledger` (the
`llm-dev:living-docs` skill): `decide`, `supersede`, `retire`, and `task
add|done|edit` change entries and tasks mechanically and refuse changes that
would fail the check.

Per-project budgets live in optional `.llm-dev/config.json` at the
working-tree root:
`{"version": 1, "state_check": {"state_words": 1000, "decisions_words": 600,
"decision_entry_words": 80}}`.
