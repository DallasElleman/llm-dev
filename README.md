# llm-dev

A plugin for LLM-assisted development workflows on Claude Code and Grok Build.
Its Python session handlers can also import Codex rollout transcripts by exact
conversation UUID; this does not install slash commands in Codex.

## Overview

**llm-dev** provides:
- **Slash Commands**: `/init-session`, `/end-session`, `/stream`, `/init-project`, `/init-workspace`, `/migrate-state`, `/ledger`, `/update-agents-md`, `/research-sweep`
- **Skills**: `/cycle` — a structured 6-phase development loop (Review/Reflect, Brainstorm, Research, Plan, Execute, Verify); `living-docs` — model-invoked upkeep of `CURRENT-STATE.md` / `CURRENT-DECISIONS.md` via the `/ledger` handler
- **Project Templates**: Standardized scaffolding for new projects
- **Workspace Templates**: Multi-project workspace structure
- **Session Tracking**: Optional conversation archival, in-flight notes, and forward-looking handoffs for institutional memory and seamless cross-session continuity
- **Multi-Stream Support**: Named, persistent work streams that sessions claim and hand off to each other

## Installation

### Grok Build

```bash
grok plugin marketplace add DallasElleman/llm-dev
grok plugin install llm-dev --trust
```

Local dogfood (this tree or a clone) — avoid enabling both this and the Claude-cache copy at once:

```bash
grok plugin install /path/to/llm-dev --trust
# or add the directory to [plugins].paths in ~/.grok/config.toml
```

Grok indexes `.grok-plugin/marketplace.json`. A plugin `source` of `"./"` (the Claude catalog form) is dropped; this repo's Grok catalog uses a git `url` source so `grok plugin list --json --available` can list `llm-dev` after the marketplace is added. Cold install from a local tree still works via `grok plugin install /path --trust`.

### Claude Code marketplace (recommended)

1. In Claude Code, run `/plugins`
2. Select **Marketplaces** → **Add Marketplace**
3. Enter `DallasElleman/llm-dev` as the marketplace source
4. Install the llm-dev plugin

### As Claude Code Plugin (manual)

```bash
git clone https://github.com/DallasElleman/llm-dev.git ~/.claude/plugins/llm-dev
```

Add to `~/.claude/settings.json`:
```json
{
  "plugins": ["~/.claude/plugins/llm-dev"]
}
```

### As Workspace Submodule

```bash
git submodule add https://github.com/DallasElleman/llm-dev.git llm-dev
```

Add to `.claude/settings.json`:
```json
{
  "plugins": ["./llm-dev"]
}
```

## Requirements

- **Python 3.12+**: Required for command handlers (`init-session`, `end-session`, `stream`, `init-project`, `init-workspace`, `migrate-state`, `ledger`, `research-sweep`)
- Works natively on **Windows**, **macOS**, and **Linux**
- No pip dependencies — standard library only
- Commands invoke `python3`. On Windows, if `python3` is not recognized, either add it to your PATH or create an alias (e.g., `doskey python3=python $*` in CMD, or `Set-Alias python3 python` in PowerShell)

## Commands

### /init-project

Create a new project from llm-dev templates.

```
/llm-dev:init-project <project-name> [--path PATH] [--description DESC] [--dry-run]
```

Copies `.project-template/` to the target directory, replaces `{{PROJECT_NAME}}`, `{{PROJECT_DESCRIPTION}}`, and related placeholders, initializes `.archive/` infrastructure, and optionally sets up a git repository.

### /init-workspace

Set up a multi-project workspace structure.

```
/llm-dev:init-workspace <workspace-name> [--path PATH] [--description DESC] [--dry-run]
```

Copies `.workspace-template/` to the target directory and initializes a git repository with an initial commit.

### /init-session

Initialize a conversation session for transcript tracking.

```
/llm-dev:init-session --session-id <full-conversation-uuid> [--model MODEL] [--user USERNAME] [--stream SLUG] [--no-stream] [--dry-run]
```

What it does:
1. Reads the current conversation number from `.archive/transcripts/_index.md` and increments it
2. Adds a placeholder entry to the transcript index
3. Creates a dated session-notes file at `.archive/session-notes/YYYYMMDD-NNN-session-notes.md`
4. Resolves and prints paths to the **prior session's** transcript, notes, and handoff for continuity
5. Prints the project's living docs (`CURRENT-STATE.md`, `CURRENT-DECISIONS.md`) to read in full, any state-check offences already present, and any state check the prior session skipped (see [Living Docs](#living-docs))

Use the full conversation UUID. For Claude Code background jobs, read `sessionId`
from `~/.claude/jobs/<job-id>/state.json`; the job directory name is a short ID.
The handler rejects truncated IDs before creating session state.

**Stream Selection** — when run, the handler offers a stream to claim:
- **No arg** (interactive): prints the stream registry and prompts you to pick. When exactly one `active` stream exists, pressing Enter selects it.
- `--stream <slug>`: claim a specific stream non-interactively. If already claimed by another session, surfaces a contention warning with the holder's session ID and notes file, then asks to confirm reclaim.
- `--no-stream`: start a free session without stream association.

The selected stream determines which prior handoff loads as resume context, whether filenames include the stream slug, and whether `/end-session` updates the stream's registry row.

**Picking up the thread** — first read `CURRENT-STATE.md` and `CURRENT-DECISIONS.md` in full (when printed), then prior-session context in this order:
1. **Handoff** — high-signal re-entry point (where we left off, what's in flight, first action)
2. **Notes** — retrospective context from the prior session
3. **Transcript** — full record; skim or skip unless the handoff references specific exchanges

### /end-session

Wind the session down — finalize session notes, write a handoff document, and archive the transcript.

```
/llm-dev:end-session <number> "<title>" --session-id <full-conversation-uuid> [--topics "t1, t2"] [--stream SLUG] [--dry-run]
```

**Flow (Claude performs these in order):**
1. **Reconcile the project's living state** — rewrite the `CURRENT-STATE.md` snapshot, delete finished tasks and add discovered ones, add/supersede/retire decisions in `CURRENT-DECISIONS.md` (on an unmigrated project, the `CURRENT-TODOs.md` ledger); update any documentation the session's work invalidated and the issue tracker (close what finished, comment what advanced, file what was discovered). What shipped goes to the CHANGELOG and handoff, never the living docs. Scoped to what this session changed, not a documentation audit.
2. **Finalize session notes** — do a final pass on `.archive/session-notes/YYYYMMDD-NNN-*-session-notes.md`, capturing what worked, lessons learned, mistakes made, and assumptions proven wrong. The handler commits notes as-is; update them before running.
3. **Read the prior handoff** — load the most recent `*-session-handoff.md` from `.archive/session-handoff/` to carry the chain forward.
4. **Write the new handoff** at `.archive/session-handoff/YYYYMMDD-NNN-session-handoff.md` — forward-looking context for the next session: where we left off, wins, in-flight work, deferred items, locked-in decisions, key references, gotchas, and a first-action pointer.
5. **Run the handler** to archive everything.

**What the handler does automatically:**
- **State check first** — on a migrated project, fails before writing anything (`STATE_CHECK_FAILED: <json>`, exit 1, in `--dry-run` too) on ticked checkboxes, `DONE`/`COMPLETE` headings, or files/decision entries over their word budgets (see [Living Docs](#living-docs))
- Adopts the session ID from the in-progress manifest and validates a supplied override
- Converts JSONL → llm-dev JSON transcript format
- Generates outcomes from file operations in the conversation
- Redacts home paths, participant names, home-path-evidenced usernames in transcript
  text, and personal emails; reports potential secrets for review
- Updates transcript index (replaces `[In Progress]` placeholder)
- Updates CHANGELOG (adds entry at top, reverse-chronological)
- Commits the bundle: transcript + session-notes + session-handoff
- Reports any project files changed outside the archive that the bundle commit did not include

**Stream behavior** — if the session held a stream claim:
- Handoff and transcript filenames include the stream slug
- The claim is released by the session's manifest becoming `complete`; the stream's `.archive/streams/<slug>.json` gets `last_touched` → now, `last_handoff` → new path
- The archive commit never includes the derived `_index.md` (git-ignored, regenerated locally); if the push fails, the handler says "NOT pushed" with the git warning instead of reporting success

**Arguments:**
- `<number>` — session number (from `/init-session`)
- `<title>` — brief title, 3–7 words
- `--stream SLUG` — override stream slug (normally auto-detected from registry)
- `--topics "t1, t2"` — comma-separated topics (auto-generated if omitted)
- `--session-id` — full conversation UUID or an exact existing Claude JSONL stem;
  truncated IDs are rejected
- `--sanitize` — accepted for compatibility; redaction is already the default
- `--skip-state-check "<reason>"` — archive despite a failing state check; the reason is recorded in the manifest and the handoff and surfaced at the next `/init-session`
- `--dry-run` — preview without writing files (the state check still runs)

### /stream

Manage work streams within a project. Streams are named, persistent units of work stored as `.archive/streams/<slug>.json`. Sessions claim one stream (or run free) at `/init-session` time, and release the claim when `/end-session` runs.

```
/llm-dev:stream <subcommand> [args]
```

| Subcommand | Description |
|---|---|
| `list [--all]` | Show streams; hides archived by default |
| `new <slug> ["<name>"]` | Register a new stream (status=active, unclaimed) |
| `join <slug>` | Claim a stream from inside an in-flight free session |
| `release` | Release this session's stream claim (session becomes free) |
| `pause <slug>` | Set stream status to paused |
| `resume <slug>` | Set stream status to active |
| `archive <slug>` | Set stream status to archived (refuses if currently claimed) |
| `rename <old-slug> <new-slug>` | Change the slug (refuses if currently claimed) |

**Examples:**
```
/llm-dev:stream list
/llm-dev:stream new website "Public-facing website"
/llm-dev:stream join website
/llm-dev:stream pause website
/llm-dev:stream archive old-experiment
/llm-dev:stream rename web web-platform
```

### /migrate-state

Opt-in move from the legacy `CURRENT-TODOs.md` ledger to `CURRENT-STATE.md` + `CURRENT-DECISIONS.md`. The agent splits the ledger (verbatim moves: tasks and state → STATE, decisions in force → DECISIONS, superseded → `.archive/decisions-superseded.md`, history → `.archive/todos-history-<YYYYMMDD>.md`), then deletes it; the handler scaffolds missing files (never overwriting) and runs the state check.

```
/llm-dev:migrate-state [--scaffold] [--check] [--dry-run] [--project-path PATH]
```

### /ledger

Mechanical upkeep of a migrated project's living docs: record, supersede or retire a decision, and add, finish or edit a task. The handler numbers entries (`D-<n>`, next after the highest), moves superseded/retired entries verbatim to `.archive/decisions-superseded.md` with a marker and date, deletes finished tasks (never ticks), and runs the `/end-session` state check on the result first — a change that would introduce an offence (ticked box, `DONE` heading, file or entry over budget) is refused and nothing is written.

```
/llm-dev:ledger decide "<decision>" --why "<reason>" --link "<link>" [--date YYYY-MM-DD]
/llm-dev:ledger supersede D-7 --by D-14
/llm-dev:ledger retire D-3 --enforced-by "<test, rule or CLAUDE.md line>"
/llm-dev:ledger task add|done|edit "<text or match>" [--text "<new>"] [--section pending|parked]
# every verb: [--dry-run] [--project-path PATH]
```

### /update-agents-md

Maintain the project's `AGENTS.md` / `CLAUDE.md` — the file injected into every
agent session, where a wasted line is a tax paid thousands of times and a wrong
line is a confident mistake repeated thousands of times.

```
/llm-dev:update-agents-md [--mode refresh|verify-refs|targeted|audit] [--sections "<list>"] [--list]
```

Run with no `--mode` and the handler computes calibration facts — staleness,
size, instruction-bearing line count, a per-section inventory, dangling
references, current branch vs. the file's deploy-branch claim — prints
`AUDIT_SCOPE_NEEDED: <JSON>`, and exits without acting. Claude presents the
scope menu, then re-invokes exactly once with the chosen mode.

| Mode | What it does |
|---|---|
| `refresh` | Re-verify volatile assertions (objective, deploy branch, module roles), fix drift, re-date. No subagents. |
| `verify-refs` | Resolve every path, markdown link, and numeric `§N` anchor; report what's broken. |
| `targeted` | Apply the audit protocol to specific sections (`--sections`). |
| `audit` | Full protocol, dispatching one read-only agent per angle. |

**Key behaviors:**
- The handler owns the arithmetic — agent self-counts are unreliable, so the counts come from the JSON, not a subagent's tally
- Audits use falsifier-before-search, and `UNVERIFIABLE-here` is a first-class verdict; removal needs evidence, not just age
- `--restamp` updates the `Last edited` date as a separate mechanical step, run after edits land
- A full audit is refused from a session that already has the file in context — an agent's copy is a session-start snapshot that subagents inherit, so the only clean channel is to hold the file aside and start a fresh session

### /research-sweep

Parallel, read-only, multi-angle research over a repository, synthesized into
one evidence-backed report. For "audit this," "review the codebase," "find
contradictions," "is this ready to ship." **Never modifies the repository** —
no file writes, no mutating git, no deploys; publishing the report anywhere
durable is opt-in and asked for explicitly at the end.

```
/llm-dev:research-sweep [--types t1,t2] [--depth quick|standard|deep] [--publish]
```

**Discovery-then-single-dispatch** (same pattern as `/init-session`'s stream
selection):
1. Run with no `--types` — the handler calibrates the repo itself (LOC by
   language, module/test counts, 90-day commit activity, branch divergence
   from the default branch, deploy config, live URL, README entry point) and
   prints the available research types with a `recommended` flag per type,
   then exits without dispatching anything.
2. Claude reports the calibration facts, then presents the seven research
   types via `AskUserQuestion` (`multiSelect: true`), split into two
   questions — **code health** (code quality/security/efficiency,
   dependency & supply chain, accessibility, coherence sweep) and **product
   & ops** (architecture & product, onboarding, pre-launch readiness) — plus
   depth and publish-preference questions, all within the tool's 4-option
   cap.
3. Claude re-invokes once with `--types <selected slugs>`, dispatching one
   read-only subagent per sub-domain, verifying findings adversarially, and
   synthesizing one report.

See [commands/research-sweep.md](commands/research-sweep.md) for the full
flow and [commands/references/research-sweep/](commands/references/research-sweep/)
for the quality contract and per-type prompt skeletons.

## Skills

### /cycle

A structured 6-phase development loop for tasks that benefit from thinking before coding.

**Phases**: Review/Reflect → Brainstorm → Research → Plan → Execute → Verify

Each phase produces a markdown file in an iteration directory (`iteration-N/`). Phases can be skipped, revisited, or delegated to superpowers skills where available. Re-invoking `/llm-dev:cycle` in the same working directory auto-increments to the next iteration.

**Key behaviors:**
- Phase gates are guided, not rigid — the user can advance, skip, revise, or go back to a prior phase
- Phases 2 (Brainstorm), 4 (Plan), 5 (Execute), and 6 (Verify) offer superpowers skill integration when those skills are available
- At any phase, parallel agent dispatch can be suggested for independent subtasks
- Iteration N+1 starts with a Review/Reflect that reads prior iteration outputs and reflects on what changed

See [skills/cycle/SKILL.md](skills/cycle/SKILL.md) for full phase details, and [skills/cycle/cycle-vs-superpowers.md](skills/cycle/cycle-vs-superpowers.md) for how `/cycle` compares to the related superpowers skills (brainstorming, writing-plans, executing-plans, verification-before-completion).

### living-docs

Model-invoked (only its description is loaded until it's needed): when an agent records, supersedes or retires a decision, or adds, finishes or changes a task, the skill supplies the rules (delete never tick, State is a snapshot, shipped work goes to the CHANGELOG/handoff, admit a decision only if a new agent would plausibly do the opposite) and drives the [`/ledger`](#ledger) handler verbs. `/end-session`'s state check stays the safety net. See [skills/living-docs/SKILL.md](skills/living-docs/SKILL.md).

## Session Tracking

Session tracking is **optional** and **command-driven**:

1. Run `/llm-dev:init-session` to begin tracking. Creates a placeholder in the transcript index, scaffolds a session-notes file, and surfaces the prior session's transcript / notes / handoff for continuity.
2. Throughout the session, update `.archive/session-notes/YYYYMMDD-NNN-session-notes.md` with what worked, lessons learned, mistakes made, and wrong assumptions. Capture wins as well as corrections.
3. At session end, run `/llm-dev:end-session`. Finalize the session notes, write a forward-looking handoff document, and the handler archives the conversation and commits the bundle.

For Codex, invoke the Python `init-session.py` and `end-session.py` handlers from
the plugin directory with `--session-id <current-thread-uuid>` and
`--project-path <project-root>`. Set `CODEX_HOME` only if Codex stores its
sessions somewhere other than `~/.codex`. Exact UUID and project matching
protect against importing a different rollout.

Archives include:
- Public user/assistant dialogue preservation (JSONL → llm-dev JSON); Codex
  non-text inputs use placeholders, and internal reasoning/tool payloads are excluded
- Auto-generated file-operation outcomes where the harness importer exposes them
- Automatic index/CHANGELOG updates
- Per-session notes for cross-session learning
- Per-session handoffs as high-signal re-entry points for the next session

## Living Docs

Documents are grouped by who reads them and when. Anything loaded every session stays small; history can grow but is never loaded by default.

- **`CURRENT-STATE.md`** — read in full every session: Direction (3–5 goals), State (a snapshot rewritten each session, never appended), Pending (delete finished tasks, never tick them), optional Parked.
- **`CURRENT-DECISIONS.md`** — decisions in force only, one `D-<n>` entry each (date, one-line decision, one-line why, a link). Superseded or retired entries move to `.archive/decisions-superseded.md` (append-only, not loaded).
- **History** stays in `.archive/CHANGELOG.md`, the handoffs, the superseded-decisions archive, and git.

`/end-session` enforces this on migrated projects (`CURRENT-STATE.md` present at the working-tree root): it fails, writing nothing, on ticked checkboxes outside code fences, headings with uppercase `DONE`/`COMPLETE`/`COMPLETED`, a file over its word budget (default 1000 for state, 600 for decisions), or a decision entry over 80 words. Budgets are configurable in `.llm-dev/config.json` (`{"version": 1, "state_check": {"state_words": …, "decisions_words": …, "decision_entry_words": …}}`). Offences present when the session started are marked as such; `--skip-state-check "<reason>"` is the escape hatch, recorded in the manifest and handoff and surfaced at the next `/init-session`. Projects still on `CURRENT-TODOs.md` get a one-line nudge toward `/llm-dev:migrate-state`, never a failure. New projects and workspaces get both files from the templates.

Day-to-day changes to decision entries and tasks go through [`/llm-dev:ledger`](#ledger) (driven by the `living-docs` skill), which applies the same check before it writes and refuses a change that would introduce an offence.

## Multi-Stream Session Tracking

Streams let multiple parallel workstreams (features, bugfixes, experiments) live in the same project without interfering with each other's handoffs and transcripts.

**How it works:**
- Streams are registered as per-stream JSON files at `.archive/streams/<slug>.json` (the legacy `## Streams` table in `CURRENT-TODOs.md` is retired)
- Each stream has a slug, name, and status (`active`/`paused`/`archived`); the derived index's `Claim` column shows which session currently owns it
- A stream is claimed iff an in-progress session manifest names it — nothing claim-related is written to a tracked file, so a live session never dirties the archive
- A session can claim one stream at `/init-session` time; the claim is released automatically when `/end-session` completes its manifest
- Claimed-stream sessions use `YYYYMMDD-NNN-<slug>-session-handoff.md` filenames so handoffs and transcripts are scoped to the stream
- A free session (no stream) runs the normal flat filename scheme

**Stream lifecycle:**
```
new → active (unclaimed) → claimed → active (unclaimed) → ... → archived
                        ↘ paused ↗
```

**Stream table** (rendered into the derived, git-ignored `.archive/transcripts/_index.md`):

| Slug | Name | Status | Claim | Since | Last Touched | Last Handoff |
|---|---|---|---|---|---|---|
| website | Public-facing website | active | unclaimed | — | 2026-05-01 | `.archive/session-handoff/...` |

Use `/llm-dev:stream list` to inspect the registry and `/llm-dev:stream new <slug>` to add streams.

## Terminology

llm-dev sits on top of two other systems that use some of the same words for different things.
Each layer adds its own vocabulary:

| Layer | Vocabulary | Role |
|---|---|---|
| **llm-dev** | streams, sessions, cycles, handoffs, notes, manifests, archive | work and memory |
| **Claude Code** (or another harness) | conversations, messages, rewind branches, `.jsonl` transcripts | conversation |
| **Git / GitHub** | repos, branches, commits, merges, forks, remotes | code state |

The layers are linked by bookkeeping, not hard links. An llm-dev session records the
conversation it wraps, and each message records the git branch it ran on. But rewinding a
conversation does not rewind git, and a stream is not a git branch.

**Words that mean different things in each layer:**

| Word | Git / GitHub | Claude Code | llm-dev |
|---|---|---|---|
| **branch** | a named ref to a line of commits | an alternate path in the conversation tree, created by rewinding or editing a message | no native use |
| **fork** | a copy of the repo under another account | informally, the split a rewind creates | no native use |
| **session** | no native use | one conversation (`<sessionId>.jsonl`) | a numbered `init-session` → `end-session` unit with a manifest, notes, handoff and transcript |
| **stream** | closest is a long-lived branch | no native use | a named line of work spanning many sessions |
| **live / dead** | reachable vs. orphaned commits (orphans are garbage-collected) | the active path vs. abandoned rewind paths (kept in the `.jsonl`) | in-progress vs. superseded session |
| **current tip** | `HEAD` | the latest leaf message | the in-progress session manifest |

**How they relate:**

- **Conversation ↔ llm-dev session:** usually 1:1. One conversation can be ended as several
  sessions, and a session can cover just one rewind path of a conversation.
- **Stream ↔ session:** 1:many over time. A free session has no stream.
- **Stream ↔ git branch:** no fixed link. A stream's work can touch several git branches, and a
  git branch can receive work from several streams.
- **Durability is opposite:** git discards orphaned commits, while Claude Code keeps abandoned
  rewind paths in the transcript. A commit made on an abandoned rewind path stays in git.
- **A cycle** (`/llm-dev:cycle`) is a process. It is neither a session (the unit of work) nor a
  stream (the line of work).

**To stay unambiguous:** say "git branch" or "chat branch", never a bare "branch". Say
"Claude Code conversation" for the `.jsonl` and "llm-dev session" for the numbered unit. Use
"stream" only for llm-dev. After rewinding a conversation that committed, revert or keep the
commit deliberately.

## Template Placeholders

Templates use placeholders replaced during initialization:
- `{{PROJECT_NAME}}` — Project directory name
- `{{PROJECT_DESCRIPTION}}` — Brief project description
- `{{TODAY_YYYY_MM_DD}}` — Initialization date
- `{{WORKSPACE_NAME}}` — Workspace directory name
- `{{WORKSPACE_DESCRIPTION}}` — Brief workspace description

See [.project-template/PLACEHOLDERS.md](.project-template/PLACEHOLDERS.md) for the full reference.

## Structure

```
llm-dev/
├── .claude-plugin/           # Plugin metadata
│   ├── marketplace.json
│   └── plugin.json
├── .project-template/        # Project scaffolding template
│   ├── .archive/
│   ├── .claude/
│   ├── .docs/
│   └── PLACEHOLDERS.md
├── .workspace-template/      # Multi-project workspace template
│   ├── .archive/
│   └── projects/
├── commands/                 # Slash commands
│   ├── end-session.md
│   ├── init-project.md
│   ├── init-session.md
│   ├── init-workspace.md
│   ├── ledger.md
│   ├── migrate-state.md
│   ├── research-sweep.md
│   ├── stream.md
│   ├── references/
│   │   └── research-sweep/
│   │       ├── report-craft.md
│   │       └── report-types.md
│   └── handlers/             # Python command handlers
│       ├── end-session.py
│       ├── init-project.py
│       ├── init-session.py
│       ├── init-workspace.py
│       ├── ledger.py
│       ├── migrate-state.py
│       ├── research-sweep.py
│       └── stream.py
├── hooks/                    # Hook configuration
│   └── hooks.json
├── skills/                   # Skill definitions
│   ├── cycle/
│   │   ├── SKILL.md
│   │   └── references/
│   │       └── phase-details.md
│   └── living-docs/
│       └── SKILL.md
└── README.md
```

## Updating

```bash
cd ~/.claude/plugins/llm-dev
git pull origin main
```

Or with submodule:
```bash
git submodule update --remote llm-dev
```

## License

MIT License

## Author

Dallas Elleman ([@DallasElleman](https://github.com/DallasElleman))
