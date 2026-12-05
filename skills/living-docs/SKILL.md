---
name: living-docs
description: Use when recording, superseding or retiring a project decision, or adding, finishing or changing a task, in an llm-dev project's CURRENT-STATE.md / CURRENT-DECISIONS.md.
---

# Living Docs

`CURRENT-STATE.md` (Direction, State, Pending, Parked) and
`CURRENT-DECISIONS.md` (`D-<n>` entries in force) are loaded every session, so
they stay small. Change entries and tasks with the `ledger` handler, not by
hand: it numbers, moves and deletes exactly, and refuses a change that would
break the rules `/end-session` enforces.

## Rules

- **Delete finished tasks; never tick them** or mark a heading DONE.
- **State is a snapshot**: rewrite it, never append history. Shipped work goes
  to the CHANGELOG and the handoff, not the living docs.
- **Admit a decision only if a new agent would plausibly do the opposite
  without it.** One-line decision, one-line why, a link for the detail.
  How-to-work rules belong in `CLAUDE.md` / `AGENTS.md`, not here.
- A decision that is replaced is **superseded** by a new one; a decision now
  enforced by a test, rule or `CLAUDE.md` line is **retired**. Both move to
  `.archive/decisions-superseded.md`. Don't edit a decision in place: decide
  the new one, then supersede the old.
- Editing State prose and Direction by hand is fine; use the verbs for
  decision entries and tasks.

## Verbs

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py decide "Docs resolve from the working tree" --why "the archive lives elsewhere in container layouts" --link "#128"
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py supersede D-7 --by D-14
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py retire D-3 --enforced-by "tests/test_state_check.py"
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py task add "Fix deploy deletions — small — #139"
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py task done "#139"
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/ledger.py task edit "#139" --text "Fix deploy deletions — Dallas reviews — #139"
```

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory two levels above
this skill's directory (`<plugin>/skills/living-docs`). Never expand an empty
variable or pick a plugin-cache version by hand.

Every verb takes `--dry-run` (compute and check, write nothing) and
`--project-path PATH` (default: cwd). Task verbs take `--section
pending|parked` (default `pending`); `done`/`edit` match a case-insensitive
substring of exactly one task. `decide` takes `--date YYYY-MM-DD` (default
today). IDs are accepted as `D-7`, `D-007` or `d-7`.

## Reading the result

The handler prints one JSON object. `ok: true` lists the `files` written and
any `offences` still present (`preexisting: true` means they were there
before this change). `ok: false` carries an `error`:

- **`refused: … new state-check offence(s)`** — the change would break a rule;
  nothing was written. `new_offences` says which and `hint` says what to do:
  over the decisions budget → supersede or retire an entry first, or shorten
  this one; over the state budget → trim State or move history out; a ticked
  box → finish the task with `task done` instead.
- **`… not found` / `existing_ids`** — the decision id or `--by` id isn't in
  `CURRENT-DECISIONS.md`; record the replacement with `decide` first.
- **`No task … matches` / `N tasks … match`** — `candidates` lists the
  section's tasks (or the matching ones); retry with a longer match.
- **`must be one line`** — one-line decision, why and task; put detail behind
  the link.
- **`still uses CURRENT-TODOs.md`** — run `/llm-dev:migrate-state` first.
  **`No living docs`** / **`… not found … --scaffold`** — run
  `/llm-dev:migrate-state --scaffold`.
- **`No '## Pending' section`** — add the heading by hand; the ledger never
  creates sections.
- **`<ErrorType>: …`** — an internal error; report it.
