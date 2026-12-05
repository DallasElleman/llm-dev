---
description: Record, supersede or retire a decision, or add, finish or edit a task, in CURRENT-DECISIONS.md / CURRENT-STATE.md
argument-hint: decide|supersede|retire|task add|done|edit … [--dry-run] [--project-path PATH]
allowed-tools: Bash(*), run_terminal_command, Read, read_file
---

# /llm-dev:ledger

Mechanical upkeep of a migrated project's living docs (see
`/llm-dev:migrate-state`): decision entries in `CURRENT-DECISIONS.md` and
tasks in `CURRENT-STATE.md`. The rules for *what* goes in them are in the
`llm-dev:living-docs` skill; this handler does the *how*.

## Handler

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py decide "<decision>" --why "<reason>" --link "<link>" [--date YYYY-MM-DD]
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py supersede D-7 --by D-14
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py retire D-3 --enforced-by "<test, rule or CLAUDE.md line>"
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py task add "<text>"                   [--section pending|parked]
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py task done "<match>"                 [--section pending|parked]
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py task edit "<match>" --text "<new>"  [--section pending|parked]
# every verb: [--dry-run] [--project-path PATH]
```

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory above this file's
`commands/` directory (for a Codex migrated skill, three levels above its
`SKILL.md`). Never expand an empty variable or pick a plugin-cache version by
hand.

- **`decide`** appends `### D-<n> — <date> — <decision>` + `Why: <why> ·
  Link: <link>` with the next number (`max + 1`, zero-padded to 3), replacing
  the template placeholder entry if present. Decision, why and link must each
  be one line.
- **`supersede` / `retire`** cut the entry verbatim and append it to
  `.archive/decisions-superseded.md` (created from the template if missing)
  followed by `superseded by D-<m> — <date>` or `retired: enforced by <X> —
  <date>`. `--by` must be an existing decision other than the target.
- **`task add`** appends `- <text>` after the section's last bullet (removing
  the template placeholder); **`task done`** deletes the matching bullet with
  its continuation lines (never ticks); **`task edit`** replaces it with `-
  <new text>`. Matching is a case-insensitive substring that must hit exactly
  one bullet; bullets inside code fences are ignored. Missing sections are an
  error, never created.

Docs resolve like `/llm-dev:migrate-state`: the working tree you edit (a
linked worktree's own files), the archive via the usual archive resolution.
The project must be migrated (`CURRENT-STATE.md` present).

## Check before write

Each verb computes the new text and runs the `/end-session` state check on
it. If the change would **introduce** an offence (ticked box, `DONE` heading,
file or entry over budget), nothing is written and the result is `ok: false`
with `new_offences` and a `hint`. Offences already present never block (except
that a file already over its word budget may shrink but not grow); they
are reported as `preexisting_offences`. Writes are atomic, UTF-8, `\n`
newlines. `--dry-run` computes and checks everything and writes nothing.

## Output

Always exit 0; stdout is one JSON object.

```json
{"ok": true, "action": "decide", "project_root": "…", "dry_run": false,
 "id": "D-009", "files": ["…/CURRENT-DECISIONS.md"],
 "offences": [], "preexisting_offences": [], "notices": []}
```

Verb-specific fields: `decide` → `id`, `entry`, `removed_placeholders`;
`supersede`/`retire` → `id`, `by` / `enforced_by`, `moved_to`,
`removed_text`, `marker`, `created_superseded_file`; `task add` → `section`,
`text`, `removed_placeholders`; `task done` → `section`, `removed_text`,
`reminder`; `task edit` → `section`, `old_text`, `text`.

Errors are `{"ok": false, "action": …, "error": "…"}` plus `existing_ids`
(unknown decision) or `candidates` (no or ambiguous task match); an internal
error is `{"ok": false, "error": "<Type>: <msg>"}`.
