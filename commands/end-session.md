---
description: End an LLM session — write handoff doc and archive transcript
argument-hint: <conversation-number> "<title>" [--topics "t1, t2"]
allowed-tools: Bash(*), run_terminal_command, Read, read_file, Write, search_replace
disable-model-invocation: true
---

# End Session

Wind the session down. Write a forward-looking **session handoff** for the
next session, then archive this conversation as a JSON transcript.

## Flow (you, the session agent, perform these in order)

1. **Reconcile the project's living state.** Before writing any session
   artifact, bring the project itself up to date with what this session
   changed: its living docs (`CURRENT-STATE.md` + `CURRENT-DECISIONS.md`; on a
   project not yet migrated, `CURRENT-TODOs.md`), any documentation the work
   invalidated, and the issue tracker. Do this *first* — the notes and
   handoff should describe a repo that already reflects the session, not work
   the repo hasn't absorbed yet. Follow the **Project State Nudge** section
   below. On a migrated project the handler **fails** (writing nothing) if the
   living docs break the rules in **State Check** below — fix and re-run.
2. **Finalize the session notes.** Before writing the handoff, do a final pass
   on this session's notes file (`.archive/session-notes/{date_yyyymmdd}-{NNN}-*-session-notes.md`):
   capture what worked, lessons learned, mistakes made, and assumptions proven
   wrong from this session. The notes are the cross-session learning artifact and
   the handler commits them **as-is** — if you don't update them now, they archive
   stale. Follow the **Session Notes Nudge** section below.
3. **Read the prior handoff** (if it exists), so you can carry the chain
   forward. Look in `.archive/session-handoff/` for the most recent
   `*-session-handoff.md`. If one exists, read it. If not, skip.
4. **Write the new handoff file** at:
   `.archive/session-handoff/{date}-{NNN}-session-handoff.md`
   where `NNN` is the zero-padded session number (e.g., `010`) and `{date}` is
   the **same `YYYYMMDD` prefix as this session's notes file** — not today's
   date. The handler dates the whole bundle (transcript, notes, handoff) from
   that start-date prefix, so a session that spans midnight stays consistent.
   Follow the **Handoff Nudge** section below.
5. **Run the transcript handler** to archive everything:
   ```bash
   python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/end-session.py <number> "<title>" --session-id <your-conversation-uuid> [--topics "topic1, topic2"] [--no-sanitize] [--no-push] [--force] [--allow-empty] [--no-handoff] [--notes-file PATH] [--handoff-file PATH] [--skip-state-check "<reason>"] [--project-path PATH] [--dry-run]
   ```

   `${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude
   Code and Grok substitute its absolute path before you read this file. If a
   handler path in this file still begins with a literal `${`, your harness
   did not substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or
   `$CLAUDE_PLUGIN_ROOT` if set and non-empty in your shell, otherwise the
   directory above this file's `commands/` directory (for a Codex migrated
   skill, three levels above its `SKILL.md`). Never expand an empty variable
   or pick a plugin-cache version by hand.

   **Always pass `--session-id <your conversation UUID>`** (on foreground
   Claude Code: the full UUID in your scratchpad directory path; for a
   background job, read `sessionId` from
   `~/.claude/jobs/<job-id>/state.json` because the directory name is a
   short job ID; on Grok: the UUIDv7 conversation id; on Codex: the full
   current thread UUID). Codex rollout discovery uses this exact ID and the
   project path; it never guesses from the newest rollout. The numbered
   in-progress manifest remains the identity
   authority — an explicit `--session-id` that disagrees with it corrects the
   manifest loudly (the sanctioned recovery for a wrongly-bound init). When
   **no** manifest carries the number, the handler now hard-errors instead of
   silently guessing from the freshest JSONL (issue #108); recover with
   `--session-id` (plus `--stream <slug>` if a released stream claim must be
   restored), or pass `--infer-session-id` only for a genuinely pre-manifest
   legacy session (refused when any other session is in progress).

## Project State Nudge

> Before the session artifacts, reconcile the **project** with what this
> session actually changed. The handoff and notes are *session* records read
> by the next agent; they are not the project's durable state. Anyone reading
> the repo cold — a contributor, a future you, a session that skips the
> handoff — sees only what's committed here.
>
> Update, in this order:
>
> - **`CURRENT-STATE.md`** (read in full every session, so keep it small):
>   - **Rewrite the State snapshot** — version, what's deployed, what's in
>     progress, known risks *as of now*. Rewrite it; never append history.
>   - **Pending: delete finished tasks, add discovered ones.** Never tick a
>     box or mark a heading DONE — delete the line. Change **Direction** only
>     if the goals really changed.
> - **`CURRENT-DECISIONS.md`** (decisions in force only):
>   - **Add** a `D-<n>` entry for a decision a new agent would plausibly
>     reverse without it — one line decision, one line why, a link.
>   - **Supersede or retire**: move an entry that is superseded (`superseded
>     by D-NN`) or now enforced by code/tests/CLAUDE.md (`retired: enforced by
>     <X>`) to `.archive/decisions-superseded.md`, with the date.
> - **Use the ledger verbs** for entries and tasks (the `llm-dev:living-docs`
>   skill; handler `commands/handlers/ledger.py`): `decide`, `supersede`,
>   `retire`, `task add`, `task done`, `task edit`. They number, move and
>   delete exactly, and refuse a change that would fail the State Check.
>   Rewrite State prose by hand.
> - **What shipped goes to the CHANGELOG and the handoff — never the living
>   docs.** They hold what is *current*; history lives in the archive and git.
>   If you trimmed or moved content to get under budget, say so in the handoff.
> - *Project not migrated yet* (`CURRENT-TODOs.md`, no `CURRENT-STATE.md`):
>   update the ledger's current state and pending work the same way, and
>   suggest `/llm-dev:migrate-state` to the user. It is not checked.
> - **Project documentation** materially invalidated by the work — `README`,
>   `CLAUDE.md`/`AGENTS.md`, design docs, command or skill docs. If the
>   session changed a behavior, flag or fix the text that still describes the
>   old one.
> - **Issue tracker** — close what the session finished (referencing the PR or
>   commit), comment progress on what it advanced, file what it discovered,
>   and correct or close what it invalidated.
>
> **Scope discipline:** reconcile what *this session* changed. This is not a
> documentation audit, and an end-session is not the place to start one. If
> you find unrelated drift, file an issue for it rather than fixing it here.
>
> **Commit what you touch.** The handler stages the archive bundle only —
> ledger and doc edits are yours to commit (they belong with the work they
> describe, not with the transcript). The handler prints a reminder listing
> anything still uncommitted outside the archive.

## State Check

On a **migrated** project (`CURRENT-STATE.md` at the root of the working tree
you edit — the stream worktree in a container, the linked worktree when you
work in one), the handler checks `CURRENT-STATE.md` and `CURRENT-DECISIONS.md`
**first** — before the version prompt and before writing anything — in live
and `--dry-run` runs alike. Each file fails on:

- a **ticked checkbox** (`- [x]`, `* [X]`, `1. [x]`) outside fenced code
  blocks — delete finished tasks instead;
- a **heading** containing uppercase `DONE`, `COMPLETE` or `COMPLETED`
  ("## Complete the lit review" is fine; body text is not checked);
- **over budget**: whole-file word count (`len(text.split())`, comments and
  code included) above `state_words` (default 1000) / `decisions_words`
  (default 600);
- (decisions only) a **`D-<n>` entry** (a `##`–`####` heading starting
  `D-<digits>`, through the next heading) above `decision_entry_words`
  (default 80).

Budgets are per project in optional `.llm-dev/config.json` at the working-tree
root: `{"version": 1, "state_check": {"state_words": 1000, "decisions_words":
600, "decision_entry_words": 80}}` (any key may be omitted; a bad value warns
and uses the default). A project with only `CURRENT-TODOs.md` gets a one-line
notice pointing to `/llm-dev:migrate-state`, never a failure; a project with
neither file is not checked. If only `CURRENT-DECISIONS.md` is missing, the
state file is still checked.

On failure the handler prints `STATE_CHECK_FAILED: <json>` on stdout
(`files`, `offences: [{file, line, rule, detail, preexisting}]`, `budgets`,
`other_live_sessions`, `instruction`) and a `file:line  rule  detail` listing
on stderr, then exits 1 **having written nothing** (no transcript, manifest,
notes/handoff copy, CHANGELOG, commit). Fix each offence and re-run in the
same turn. A passing run prints `State check: passed (...)`.

`/init-session` records the offences already present at session start; any
such offence is marked `(present at session start — not introduced by this
session)`. When other sessions are live, the error names them — a parallel
session may have introduced a line. If an offence is genuinely not yours to fix
now, re-run with `--skip-state-check "<reason>"`: the check still runs, the
archive proceeds, and the reason + offence count are recorded in the manifest
(`state_check_skipped`), appended to the handoff as `## State Check Skipped`,
and surfaced at the next `/init-session`. Skipping is allowed, never silent.

## Session Notes Nudge

> Before the handoff, take a moment to finalize the session notes — they're the
> retrospective, cross-session learning artifact (the handoff is forward-looking;
> don't duplicate between them).
>
> Update the notes file with anything from this session not already captured:
>
> - **What worked** — validated approaches, decisions worth repeating.
> - **Lessons learned** — broadly applicable insights.
> - **Mistakes made** — and how they were corrected.
> - **Assumptions proven wrong** — what you believed that turned out false.
> - **Other observations** — durable, non-obvious findings worth distilling later.
>
> Favor specific, durable observations over play-by-play narration. Capture wins
> as readily as misses — positive validations fuel future improvement too. If the
> notes were kept current throughout the session, this is a quick confirmation
> pass, not a rewrite.

## Handoff Nudge

> Alright — good place to wind the session down. Let's write a handoff
> document for the next session.
>
> The audience is a fresh agent instance picking up this thread cold. Your
> job is to help them retain and resume the progress made here without
> losing the thread. Try to include only high-signal context toward that
> end. This document is the next session's high-signal **re-entry point**.
>
> **The bar:** A reader with only this handoff (no transcript, no
> session-notes) should know (a) where we left off, (b) what's in flight,
> (c) what's already decided so they don't re-litigate it, and (d) which
> artifacts to read first.
>
> **Rules:**
> - **Forward-looking, not retrospective.** Lessons-learned go in
>   session-notes; what's *next* goes here. Don't duplicate either document.
> - **Specific over general.** Branch names, PR numbers, file paths, line
>   refs. "Resume the migration after PR #29 merges" beats "continue with
>   migrations."
> - **Reasoning for course-corrections.** If the session deviated from its
>   original plan — dropped, deferred, or pivoted — write the *why* in one
>   sentence.
> - **Carry the chain forward.** Read the prior handoff before writing this
>   one. If threads from session N-1 (or earlier) are still unresolved and
>   didn't land this session, reference them here by path so the chain
>   doesn't snap when this becomes the only handoff loaded next time.
>
> **Sections** (omit any that have no content — do not write "(none)"):
>
> 1. **Where We Left Off** — 1–3 sentences, the situation at session end.
> 2. **Wins This Session** — concrete things that landed cleanly: PRs
>    merged, features verified, tests passing, decisions resolved. The next
>    session uses this to know what *not* to redo and what to build on.
>    Capture wins as readily as you capture course-corrections — positive
>    progress is also context worth carrying forward.
> 3. **Active Branches / PRs / Issues** — names, numbers, current state.
> 4. **In-Flight Work** — tasks mid-implementation, with file paths and
>    what specifically remains.
> 5. **Deferred or Course-Corrected** — planned-but-not-done items, each
>    with the reason in one sentence.
> 6. **Locked-In Decisions** — durable conclusions reached this session.
> 7. **Key References** — paths/links to plans, design specs, prior
>    handoffs with live threads, related external docs.
> 8. **Gotchas** — specific traps in the *current* work-in-flight (not
>    generalized lessons).
> 9. **First Action for Next Session** — write this as an instruction the
>    next agent will read at the top of `/init-session`. Format:
>    *"Start by reading X, Y, and Z. Then greet the user, relay your
>    understanding of where we left off, and ask whether anything has
>    changed since the last session or whether we should resume where we
>    left off. Don't jump into action — pick up the thread first."*
>    Adapt the specific reads and the A/B/C items to this session's state.
>
> **Length:** roughly 1–2 screens of markdown. Longer means you're keeping
> noise; much shorter means you're leaving threads dangling.

## Stream Behavior

If the session held a stream claim at end time:
- Handoff and transcript filenames include the stream slug.
- The claim is released by the session's manifest becoming `complete` (a
  stream is claimed iff an in-progress manifest names it; nothing claim-related
  is stored in the stream file).
- The stream's `.archive/streams/<slug>.json` file is updated with its
  persistent fields only: `last_touched` → now, `last_handoff` → new path
  (legacy `claim`/`since` keys are dropped).
- If another session reclaimed the stream mid-flow (this session's manifest
  was marked `superseded`, or a newer in-progress manifest names the stream),
  the handoff body is prepended with a "claim was reassigned" note and the
  stream file is left untouched.

If the session was free, today's behavior is preserved: flat filenames
and no stream interaction.

## What the Handler Does Automatically

1. **Resolves session identity by number** — Adopts the `session_id` and
   `stream` from the in-progress manifest whose `number` matches the argv
   conversation number (written by `/init-session`). This is authoritative and
   stays correct under concurrent same-project conversations. When no
   manifest carries the number this is a **hard error** (issue #108 — the
   old silent live-scan fallback is retired); recover with an explicit
   `--session-id`, or `--infer-session-id` for pre-manifest legacy sessions.
   An explicit `--session-id` overrides the manifest's recorded id, loudly
   correcting it (the sanctioned recovery for a wrongly-bound init).
2. **Converts the harness transcript** — Claude Code JSONL, Grok
   `updates.jsonl`, or a Codex rollout JSONL → llm-dev JSON. Codex import
   preserves public user/assistant text, timestamps, model, and tool names;
   non-text input gets a placeholder. It excludes reasoning, system/developer
   instructions, tool arguments, and tool results. File changes from Codex's
   wrapped tool calls are not inferred. A real stored ID with no matching
   transcript is a hard error; never substitute another session.
3. **Generates outcomes** — Analyzes conversation for files created/modified
4. **Scans for PII** — Checks home paths, names, known usernames in transcript
   text, emails, and potential secrets before commit. Home paths, names and
   personal emails are redacted by default; potential secrets are reported for
   review. The known-username rule uses identities evidenced by home paths in
   this transcript and applies to narrative fields, not JSON keys or roles.
5. **Finalizes the manifest** — Sets `ended_at`, `status: complete`, `title`,
   `conversation_id`, and the `files` map on this session's manifest
6. **Regenerates the derived index** — `.archive/transcripts/_index.md` is
   re-rendered from the manifests + per-stream JSON (a local build artifact:
   git-ignored via `.archive/.gitignore`, never committed or hand-edited)
7. **Updates CHANGELOG** — Adds new entry at top (reverse-chronological)
8. **Commits the bundle by layout** — container (`.archive/` worktree of
   `llm-dev-archive`) → archive sync; in-place `.archive/` → `git add`/`commit`
   on the current branch. Stages transcript + manifest + per-stream JSON +
   CHANGELOG + session-notes + session-handoff + `.archive/.gitignore`. In a
   legacy archive whose `_index.md` is still tracked, the same commit
   `git rm --cached`s it (the file stays on disk). A missing handoff at the
   resolved slug is a hard error (pass `--no-handoff` to archive without one).
   An `.archive/` that is its own repository (e.g. a submodule) outside the
   container layout is reported as **Archive NOT committed**.
9. **Pushes the commit** — Pushes by default (best-effort and non-fatal). The
   container sync uses a plain `git pull --rebase` (no `--autostash`) before
   pushing; if that or the push fails, the handler prints **Archive committed
   locally, NOT pushed** with every git warning instead of "Archive synced".
   Pass `--no-push` to skip.

Whenever the archive was not committed, or committed but not pushed, the
handler still exits 0 but prints `ARCHIVE_SYNC_INCOMPLETE: <JSON>`
(`{"committed", "pushed", "warnings"}`) and ends with "Done (with problems)"
rather than "archived successfully". Surface the warnings to the user; once the
cause is fixed, `/llm-dev:archive-sync` with no paths (push only) pushes the
durable local commit.

### Ending from a linked worktree

From a linked git worktree of an in-place repo (e.g. a background job after
`EnterWorktree`, under `.claude/worktrees/<name>/`), the handler uses the
**main checkout's** `.archive/`, not the worktree's committed copy, and says so
on stderr. The in-progress manifest, notes, and stream claim live only there;
the archive commit lands on the main checkout's branch. If the harness won't
let you edit the main checkout, write the notes and handoff inside the worktree
under `.llm-dev-drafts/` (git-ignored by its own `*` `.gitignore`; create it if
init didn't), then pass `--notes-file PATH --handoff-file PATH`. Container
layouts (`.bare/`) are unaffected.

## Arguments

- `conversation-number` — The session number (from `/init-session`)
- `title` — Brief title, 3-7 words (e.g., "Plugin Development and Testing")
- `--stream <slug>` — Override stream slug for this session. By default, end-session takes the stream from this session's manifest (the in-progress manifest naming a stream is the claim); pass `--stream` only to force a specific slug or override.
- `--topics "t1, t2"` — Optional comma-separated topics (auto-generated if omitted)
- `--no-sanitize` — Disable automatic PII redaction. By default `/end-session` redacts home paths, participant names, home-path-evidenced standalone usernames in transcript text, and personal emails; pass this to restore the interactive commit/sanitize/abort prompt (or, non-interactively, the `PII_REVIEW_NEEDED` abort). (`--sanitize` is still accepted but redundant.)
- `--no-push` — Skip pushing the archive commit. By default the handler pushes the current branch to its remote (best-effort; a missing upstream just warns).
- `--force` — Re-finalize even if this session number's manifest is already `complete` (a re-run). Without it, an already-archived number is a hard error to prevent silently overwriting a completed manifest. A session that claimed its stream *after* init has no stream on its manifest, and the claim is released by the first run — so a `--force` re-run of one of those also needs an explicit `--stream <slug>`.
- `--allow-empty` — Archive even when a transcript file was found on disk but imported **zero** dialogue entries. Without it this is a hard error: a file that imports to nothing is the signature of a broken importer, not an empty session (issue #96 shipped precisely because nothing checked). Use it only for a session that genuinely had no dialogue.
- `--no-handoff` — Archive without requiring a session-handoff at the resolved stream slug (downgrades the missing-handoff hard error to a notice).
- `--notes-file PATH` — Copy PATH into the archive as this session's notes (replacing the init template) before archiving. The path is checked up front; a missing file is an error and nothing is written.
- `--handoff-file PATH` — Copy PATH into the archive as this session's handoff before the missing-handoff check. Same validation as `--notes-file`.
- `--skip-state-check "<reason>"` — Archive even though the living docs fail the **State Check**. The reason is required (an empty one is rejected before anything is written) and is recorded in the manifest and the handoff and surfaced at the next `/init-session`.
- `--project-path PATH` — Explicit project root to search from (default: cwd). Use this when running from a parent workspace so the correct project's `.archive/` is targeted instead of the workspace's.
- `--session-id ID` — This conversation's full UUID or exact existing Claude JSONL stem. Truncated IDs are rejected before archival begins. **Always pass it** — it cross-corrects a wrongly-bound manifest and is the required recovery input when no manifest carries the session number.
- `--infer-session-id` — Last-resort opt-in to freshest-JSONL inference when no manifest carries the number (pre-manifest legacy sessions only). Prints what it inferred; refused when any other in-progress manifest exists.
- `--dry-run` — Preview without writing files (the state check still runs and can fail)

## Example

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/end-session.py 10 "Session Handoff Feature" --session-id 2e253377-e4e8-4887-99a5-4cb67c3d0b63 --topics "session-handoff, end-session, plugin"
```

## After Running

Verify the output:
- Handoff file at `.archive/session-handoff/YYYYMMDD-NNN-session-handoff.md`
- Transcript file in `.archive/transcripts/`
- The session manifest at `.archive/sessions/<dir>/manifest.json` finalized
  (`status: complete`)
- The derived `.archive/transcripts/_index.md` regenerated with the entry
  (on disk only; it is not committed)
- CHANGELOG has new entry at top
- The bundle (transcript + manifest + per-stream JSON + CHANGELOG +
  session-notes + session-handoff) included in the same commit
- "Archive synced" / "archived successfully" — not "NOT pushed" or
  `ARCHIVE_SYNC_INCOMPLETE`

If the auto-generated outcomes need refinement, edit the transcript JSON directly.

## After End-Session: Addendum

If work continues after `/end-session` (PRs merged, branches promoted, a default
branch changed), record it so the next session sees it:

1. Find this session's handoff in its manifest,
   `<archive>/sessions/<YYYYMMDD>-<session-uuid>/manifest.json`: `files.handoff`
   (and `files.notes`) are paths relative to the archive. Use these rather than
   guessing a dated filename; end-session may have used a different `YYYYMMDD`
   than init.
2. Append a dated `## Post-end-session addendum (YYYY-MM-DD)` section to the end
   of the handoff with the facts the next session needs. Edit the notes too if
   there's a lesson worth keeping.
3. Commit exactly those files:
   `python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/archive-sync.py <archive>/<files.handoff> [<archive>/<files.notes>]`

No version bump, no transcript re-snapshot, no manifest change. For substantial
re-work, re-run `/end-session --force` instead.
