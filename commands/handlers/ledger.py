#!/usr/bin/env python3
"""Living-docs ledger (#138): record, supersede and retire decisions in
CURRENT-DECISIONS.md, and add, finish and edit tasks in CURRENT-STATE.md, as
code instead of procedure.

Every verb computes the new text, runs the same state check end-session
enforces, and refuses (writes nothing) when the change would introduce a new
offence; offences already present never block, except that a file already over
its word budget may shrink but not grow. Writes are atomic. Always
exits 0; stdout is one JSON object.

Usage:
  ledger.py decide "<decision>" --why "<reason>" --link "<link>" [--date YYYY-MM-DD]
  ledger.py supersede D-7 --by D-14
  ledger.py retire D-3 --enforced-by "<test, rule or CLAUDE.md line>"
  ledger.py task add "<text>"                     [--section pending|parked]
  ledger.py task done "<match>"                   [--section pending|parked]
  ledger.py task edit "<match>" --text "<new>"    [--section pending|parked]
  common: [--project-path PATH] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _archive
import _plugin
import _state_check as sc

_ID_RE = re.compile(r"^[dD]-(\d+)$")
_PLACEHOLDER_RE = re.compile(r"^_\(.*\)_$")
_BULLET_RE = re.compile(r"^[-*] ")
_TASK_PLACEHOLDER_RE = re.compile(r"^[-*] _\(.*\)_\s*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DONE_REMINDER = "shipped work goes to the CHANGELOG and handoff"


class LedgerError(Exception):
    """A refusal caused by input or project state; reported as ok:false with
    any extra fields (never a crash)."""

    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.extra = extra


class _ArgError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would exit 2 with text on stderr
        raise _ArgError(f"{self.prog}: {message}")


# --------------------------------------------------------------------------- text helpers

def fmt_id(n: int) -> str:
    return f"D-{n:03d}"


def parse_id(raw: str) -> int:
    m = _ID_RE.match(raw.strip())
    if not m:
        raise LedgerError(f"{raw!r} is not a decision id (expected D-<n>, e.g. D-7 or D-007)")
    return int(m.group(1))


def is_placeholder(span: sc.DecisionSpan) -> bool:
    """A template placeholder entry: its title part (after the second ` — `)
    or its whole heading text is `_(...)_`."""
    text = re.sub(r"^\s*#+\s*", "", span.heading).strip()
    parts = text.split(" — ")
    title = " — ".join(parts[2:]).strip() if len(parts) > 2 else ""
    return bool(_PLACEHOLDER_RE.match(text) or (title and _PLACEHOLDER_RE.match(title)))


def one_line(label: str, value: str) -> str:
    if "\n" in value or "\r" in value:
        raise LedgerError(f"{label} must be one line (one-line decision, one-line why, "
                          f"one-line task; details belong behind a link)")
    value = value.strip()
    if not value:
        raise LedgerError(f"{label} is empty")
    return value


def cut(lines: list[str], start: int, end: int) -> list[str]:
    """Remove lines[start:end] and collapse the blank-line run left at the seam."""
    out = lines[:start] + lines[end:]
    while 0 < start < len(out) and not out[start - 1].strip() and not out[start].strip():
        del out[start]
    return out


def finish(lines: list[str]) -> str:
    """Join with `\\n`; no trailing blank lines; exactly one final newline."""
    lines = list(lines)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines) + "\n" if lines else ""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if path.exists():
            os.chmod(tmp, stat.S_IMODE(path.stat().st_mode))
        else:
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- tasks

@dataclass
class Bullet:
    start: int
    end: int        # exclusive
    first: str      # first line, as written
    text: str       # marker stripped, continuation lines joined with spaces


def bullets(lines: list[str], sec_start: int, sec_end: int) -> list[Bullet]:
    """Bullets in a section body: `- ` / `* ` at column 0 (outside fences)
    plus continuation lines indented >= 2 spaces, until a blank line or the
    next bullet/heading."""
    outside = sc._unfenced(lines)
    out: list[Bullet] = []
    i = sec_start + 1
    while i < sec_end:
        if outside[i] and _BULLET_RE.match(lines[i]):
            j = i + 1
            while (j < sec_end and lines[j].strip() and lines[j].startswith("  ")
                   and not (outside[j] and sc._is_heading(lines[j]))):
                j += 1
            parts = [lines[i][2:].strip()] + [ln.strip() for ln in lines[i + 1:j]]
            out.append(Bullet(i, j, lines[i], " ".join(p for p in parts if p)))
            i = j
        else:
            i += 1
    return out


# --------------------------------------------------------------------------- change model

@dataclass
class Write:
    path: Path
    old: str
    new: str
    kind: str | None    # "state" / "decisions" are checked; None (archive) is not


@dataclass
class Change:
    writes: list[Write]
    fields: dict = field(default_factory=dict)


@dataclass
class Ctx:
    root: Path
    archive_dir: Path | None

    @property
    def decisions(self) -> Path:
        return self.root / sc.DECISIONS_FILE

    @property
    def state(self) -> Path:
        return self.root / sc.STATE_FILE


def _require(ctx: Ctx, path: Path) -> None:
    mode = sc.project_mode(ctx.root)
    if mode == sc.MODE_LEGACY:
        raise LedgerError(
            f"{ctx.root} still uses {sc.LEGACY_FILE}; run /llm-dev:migrate-state to split "
            f"it into {sc.STATE_FILE} + {sc.DECISIONS_FILE} first.")
    if mode == sc.MODE_NONE:
        raise LedgerError(
            f"No living docs found at {ctx.root} (no {sc.STATE_FILE}); run "
            f"/llm-dev:migrate-state --scaffold to create them.")
    if not path.is_file():
        raise LedgerError(
            f"{path.name} not found at {ctx.root}; run /llm-dev:migrate-state --scaffold "
            f"to create it from the template.")


# --------------------------------------------------------------------------- decisions

def do_decide(ctx: Ctx, args) -> Change:
    decision = one_line("decision", args.decision)
    if _PLACEHOLDER_RE.match(decision):
        raise LedgerError("decision text looks like a template placeholder `_(...)_`; the "
                          "next `decide` would delete it — write the decision itself")
    why = one_line("--why", args.why)
    link = one_line("--link", args.link)
    date = args.date or datetime.now().strftime("%Y-%m-%d")
    try:
        if not _DATE_RE.match(date):
            raise ValueError
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise LedgerError(f"--date {date!r} is not a YYYY-MM-DD date") from None
    _require(ctx, ctx.decisions)

    text = read(ctx.decisions)
    lines = text.splitlines()
    spans = sc.decision_spans(text)
    placeholders = [s for s in spans if is_placeholder(s)]
    real = [s.number for s in spans if not is_placeholder(s)]
    # Ids in the superseded archive stay taken: reusing one would make its
    # `superseded by D-NN` markers ambiguous.
    if ctx.archive_dir is not None:
        sup = sc.superseded_path(ctx.archive_dir)
        if sup.is_file():
            real += [s.number for s in sc.decision_spans(read(sup)) if not is_placeholder(s)]
    number = max(real) + 1 if real else 1
    for s in reversed(placeholders):
        lines = cut(lines, s.start, s.end)
    while lines and not lines[-1].strip():
        lines.pop()
    new_entry = [f"### {fmt_id(number)} — {date} — {decision}", "",
                 f"Why: {why} · Link: {link}"]
    new = finish(lines + ([""] if lines else []) + new_entry)
    return Change([Write(ctx.decisions, text, new, "decisions")], {
        "id": fmt_id(number),
        "entry": "\n".join(new_entry),
        "removed_placeholders": [s.heading for s in placeholders],
    })


def _move_out(ctx: Ctx, target_raw: str, marker_for) -> Change:
    target = parse_id(target_raw)
    _require(ctx, ctx.decisions)
    if ctx.archive_dir is None:
        raise LedgerError(
            f"No .archive/ found for {ctx.root}; superseded decisions are archived in "
            f".archive/{sc.SUPERSEDED_REL}.")
    text = read(ctx.decisions)
    spans = [s for s in sc.decision_spans(text) if not is_placeholder(s)]
    existing = [fmt_id(s.number) for s in spans]
    matches = [s for s in spans if s.number == target]
    if not matches:
        raise LedgerError(f"{fmt_id(target)} not found in {sc.DECISIONS_FILE}",
                          existing_ids=existing)
    if len(matches) > 1:
        raise LedgerError(
            f"{fmt_id(target)} appears {len(matches)} times in {sc.DECISIONS_FILE} "
            f"(lines {', '.join(str(s.start + 1) for s in matches)}); fix the duplicate by hand",
            existing_ids=existing)
    marker, extra = marker_for(target, {s.number for s in spans}, existing)

    span = matches[0]
    lines = text.splitlines()
    entry_text = "\n".join(lines[span.start:span.end])
    new_decisions = finish(cut(lines, span.start, span.end))

    sup = sc.superseded_path(ctx.archive_dir)
    created = not sup.is_file()
    if created:
        template = _plugin.plugin_root() / ".project-template" / ".archive" / sc.SUPERSEDED_REL
        sup_old = sc.render_template(template, sc.project_name(ctx.root))
    else:
        sup_old = read(sup)
    base = sup_old.rstrip("\n")
    sup_new = (base + "\n\n" if base.strip() else "") + entry_text + "\n\n" + marker + "\n"
    return Change(
        # Archive first: a failure between the two writes duplicates, never loses.
        [Write(sup, "" if created else sup_old, sup_new, None),
         Write(ctx.decisions, text, new_decisions, "decisions")],
        {"id": fmt_id(target), "moved_to": str(sup), "removed_text": entry_text,
         "marker": marker, "created_superseded_file": created, **extra})


def do_supersede(ctx: Ctx, args) -> Change:
    def marker_for(target, numbers, existing):
        by = parse_id(args.by)
        if by == target:
            raise LedgerError(f"--by {fmt_id(by)} is the decision being superseded; record "
                              f"the replacement with `decide` first")
        if by not in numbers:
            raise LedgerError(f"--by {fmt_id(by)} not found in {sc.DECISIONS_FILE}; record "
                              f"the replacement with `decide` first", existing_ids=existing)
        today = datetime.now().strftime("%Y-%m-%d")
        return f"superseded by {fmt_id(by)} — {today}", {"by": fmt_id(by)}
    return _move_out(ctx, args.id, marker_for)


def do_retire(ctx: Ctx, args) -> Change:
    enforced_by = one_line("--enforced-by", args.enforced_by)

    def marker_for(target, numbers, existing):
        today = datetime.now().strftime("%Y-%m-%d")
        return f"retired: enforced by {enforced_by} — {today}", {"enforced_by": enforced_by}
    return _move_out(ctx, args.id, marker_for)


# --------------------------------------------------------------------------- tasks

def _section(text: str, name: str) -> tuple[int, int]:
    span = sc.section_span(text, name)
    if span is None:
        raise LedgerError(f"No '## {name.capitalize()}' section in {sc.STATE_FILE}; add the "
                          f"heading by hand (the ledger never creates sections)")
    return span


def _find(lines: list[str], text: str, section: str, needle: str) -> Bullet:
    start, end = _section(text, section)
    found = bullets(lines, start, end)
    want = needle.casefold()
    hits = [b for b in found if want in b.text.casefold()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise LedgerError(f"No task in {section.capitalize()} matches {needle!r}",
                          candidates=[b.first for b in found])
    raise LedgerError(f"{len(hits)} tasks in {section.capitalize()} match {needle!r}; "
                      f"use a longer match", candidates=[b.first for b in hits])


def do_task(ctx: Ctx, args) -> Change:
    _require(ctx, ctx.state)
    section = args.section
    if args.task_verb == "add":
        new_text = one_line("task text", args.text)
    elif args.task_verb == "edit":
        new_text = one_line("--text", args.new_text)
    needle = None
    if args.task_verb in ("done", "edit"):
        needle = one_line("match", args.match)

    text = read(ctx.state)
    lines = text.splitlines()
    fields: dict = {"section": section.capitalize()}

    if args.task_verb == "add":
        start, end = _section(text, section)
        placeholders = [b for b in bullets(lines, start, end)
                        if b.end == b.start + 1 and _TASK_PLACEHOLDER_RE.match(b.first)]
        for b in reversed(placeholders):
            lines = cut(lines, b.start, b.end)
        start, end = _section("\n".join(lines), section)
        found = bullets(lines, start, end)
        if found:
            lines.insert(found[-1].end, f"- {new_text}")
        else:
            at = start + 1
            if at < len(lines) and not lines[at].strip():
                at += 1
            else:
                lines.insert(at, "")
                at += 1
            lines.insert(at, f"- {new_text}")
            if at + 1 < len(lines) and lines[at + 1].strip():
                lines.insert(at + 1, "")
        fields.update(text=new_text, removed_placeholders=[b.first for b in placeholders])
    else:
        b = _find(lines, text, section, needle)
        removed = "\n".join(lines[b.start:b.end])
        if args.task_verb == "done":
            lines = cut(lines, b.start, b.end)
            fields.update(removed_text=removed, reminder=DONE_REMINDER)
        else:
            lines[b.start:b.end] = [f"- {new_text}"]
            fields.update(old_text=removed, text=new_text)
    return Change([Write(ctx.state, text, finish(lines), "state")], fields)


# --------------------------------------------------------------------------- gate + apply

def _offence_dict(o: sc.Offence) -> dict:
    return {**o.to_dict(), "text": o.text}


def _hint(offences: list[sc.Offence]) -> str:
    hints = []
    for o in offences:
        if o.rule == sc.RULE_ENTRY_BUDGET:
            h = ("entry over budget: shorten it to a one-line decision and one-line why "
                 "with details behind the link")
        elif o.rule == sc.RULE_FILE_BUDGET and o.file == sc.DECISIONS_FILE:
            h = ("decisions over budget: supersede or retire an entry first (`ledger "
                 "supersede` / `ledger retire`), or shorten entries")
        elif o.rule == sc.RULE_FILE_BUDGET:
            h = ("state over budget: trim State or move history out (CHANGELOG, handoff, "
                 ".archive/)")
        elif o.rule == sc.RULE_CHECKBOX:
            h = "ticked checkbox: finish tasks with `ledger task done` (delete, never tick)"
        else:
            h = ("DONE/COMPLETE heading: shipped work goes to the CHANGELOG and handoff, not "
                 "the living docs")
        if h not in hints:
            hints.append(h)
    return "; ".join(hints)


def _check(write: Write, text: str, budgets: dict) -> list[sc.Offence]:
    return sc.check_text(text, kind=write.kind, filename=write.path.name, budgets=budgets)


def apply(ctx: Ctx, action: str, change: Change, dry_run: bool) -> dict:
    budgets, _ = sc.load_budgets(ctx.root)
    before = sc.check_project(ctx.root)
    preexisting: list[sc.Offence] = []
    introduced: list[sc.Offence] = []
    for w in change.writes:
        if w.kind is None:
            continue
        old = _check(w, w.old, budgets)
        pool = Counter(o.fingerprint() for o in old)
        grows = sc.count_words(w.new) > sc.count_words(w.old)
        for o in _check(w, w.new, budgets):
            # A file already over budget may shrink, never grow: its fingerprint
            # carries no size, so without this check it would always match.
            if o.rule == sc.RULE_FILE_BUDGET and grows:
                introduced.append(o)
            elif pool[o.fingerprint()] > 0:
                pool[o.fingerprint()] -= 1
            else:
                introduced.append(o)
        preexisting.extend(old)
    report = {"action": action, "project_root": str(ctx.root), "dry_run": dry_run,
              **change.fields}
    if introduced:
        return {"ok": False, **report,
                "error": (f"refused: this change would introduce {len(introduced)} new "
                          f"state-check offence(s); nothing was written"),
                "new_offences": [_offence_dict(o) for o in introduced],
                "preexisting_offences": [_offence_dict(o) for o in preexisting],
                "hint": _hint(introduced), "files": []}

    if dry_run:
        # Simulate the post-write check on the would-be texts.
        after = sc.CheckResult(root=ctx.root, mode=before.mode, budgets=budgets,
                               notices=list(before.notices), warnings=list(before.warnings))
        overrides = {w.path.name: w for w in change.writes if w.kind is not None}
        for name, kind in ((sc.STATE_FILE, "state"), (sc.DECISIONS_FILE, "decisions")):
            if name in overrides:
                text = overrides[name].new
            elif (ctx.root / name).is_file():
                text = read(ctx.root / name)
            else:
                continue
            after.offences.extend(sc.check_text(text, kind=kind, filename=name,
                                                budgets=budgets))
    else:
        for w in change.writes:
            atomic_write(w.path, w.new)
        after = sc.check_project(ctx.root)
    sc.mark_preexisting(after.offences, sc.baseline(before))
    return {"ok": True, **report,
            "files": [str(w.path) for w in change.writes],
            "offences": [_offence_dict(o) for o in after.offences],
            "preexisting_offences": [_offence_dict(o) for o in preexisting],
            "notices": list(after.warnings) + list(after.notices)}


# --------------------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    common = _Parser(add_help=False)
    common.add_argument("--project-path", default=None, metavar="PATH",
                        help="Explicit project root (default: cwd)")
    common.add_argument("--dry-run", action="store_true",
                        help="Compute and check the change, write nothing")
    section = _Parser(add_help=False)
    section.add_argument("--section", choices=("pending", "parked"), default="pending",
                         type=str.lower, help="CURRENT-STATE.md section (default: pending)")

    parser = _Parser(prog="ledger.py",
                     description="Update CURRENT-DECISIONS.md / CURRENT-STATE.md entries")
    verbs = parser.add_subparsers(dest="verb", required=True, parser_class=_Parser)

    p = verbs.add_parser("decide", parents=[common], help="Record a new decision")
    p.add_argument("decision")
    p.add_argument("--why", required=True)
    p.add_argument("--link", required=True)
    p.add_argument("--date", default=None, help="YYYY-MM-DD (default: today)")

    p = verbs.add_parser("supersede", parents=[common],
                         help="Move a decision to the superseded archive")
    p.add_argument("id")
    p.add_argument("--by", required=True, help="The decision that replaces it")

    p = verbs.add_parser("retire", parents=[common],
                         help="Archive a decision now enforced elsewhere")
    p.add_argument("id")
    p.add_argument("--enforced-by", required=True,
                   help="The test, rule or CLAUDE.md line that enforces it now")

    task = verbs.add_parser("task", help="Add, finish or edit a task")
    tverbs = task.add_subparsers(dest="task_verb", required=True, parser_class=_Parser)
    p = tverbs.add_parser("add", parents=[common, section], help="Append a task")
    p.add_argument("text")
    p = tverbs.add_parser("done", parents=[common, section],
                          help="Delete a finished task (never tick)")
    p.add_argument("match")
    p = tverbs.add_parser("edit", parents=[common, section], help="Replace a task's text")
    p.add_argument("match")
    p.add_argument("--text", dest="new_text", required=True)
    return parser


HANDLERS = {"decide": do_decide, "supersede": do_supersede, "retire": do_retire,
            "task": do_task}


def main(argv: list[str] | None = None) -> int:
    action = None
    try:
        try:
            args = build_parser().parse_args(argv)
        except _ArgError as e:
            print(json.dumps({"ok": False, "error": str(e)}, indent=2, ensure_ascii=False))
            return 0
        action = args.verb if args.verb != "task" else f"task {args.task_verb}"
        start = Path(args.project_path).resolve() if args.project_path else Path.cwd()
        archive_dir = _archive.resolve_archive_dir(start)
        root = sc.docs_root(start, archive_dir)
        ctx = Ctx(root=root, archive_dir=archive_dir)
        try:
            change = HANDLERS[args.verb](ctx, args)
            report = apply(ctx, action, change, args.dry_run)
        except LedgerError as e:
            report = {"ok": False, "action": action, "project_root": str(root),
                      "dry_run": args.dry_run, "error": str(e), **e.extra}
    except Exception as e:  # never crash a handler
        print(json.dumps({"ok": False, "action": action,
                          "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 0
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
