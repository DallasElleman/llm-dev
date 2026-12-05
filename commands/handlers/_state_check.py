"""Living-docs state check (#128): CURRENT-STATE.md + CURRENT-DECISIONS.md.

One source for the rules end-session enforces, init-session baselines, and
migrate-state reports:

- a ticked checkbox (`- [x]`, `1. [x]`) outside fenced code blocks;
- an ATX heading containing uppercase `DONE` / `COMPLETE` / `COMPLETED`;
- a file over its word budget (`len(text.split())`, whole file);
- (decisions only) a `D-<n>` entry over the per-entry word budget.

Only migrated projects (CURRENT-STATE.md present at the docs root) are checked.
A project still on CURRENT-TODOs.md gets a one-line notice, never a failure.

Budgets come from the optional `.llm-dev/config.json` at the docs root:
`{"version": 1, "state_check": {"state_words": 1000, "decisions_words": 600,
"decision_entry_words": 80}}`. Bad config warns and falls back to defaults.

Stdlib only; Python 3.12+. Never raises on file content.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import _archive

STATE_FILE = "CURRENT-STATE.md"
DECISIONS_FILE = "CURRENT-DECISIONS.md"
LEGACY_FILE = "CURRENT-TODOs.md"
SUPERSEDED_REL = "decisions-superseded.md"  # under .archive/
CONFIG_REL = Path(".llm-dev") / "config.json"

DEFAULT_BUDGETS = {
    "state_words": 1000,
    "decisions_words": 600,
    "decision_entry_words": 80,
}

MODE_MIGRATED = "migrated"
MODE_LEGACY = "legacy"
MODE_NONE = "none"

RULE_CHECKBOX = "ticked-checkbox"
RULE_DONE_HEADING = "done-heading"
RULE_FILE_BUDGET = "file-over-budget"
RULE_ENTRY_BUDGET = "entry-over-budget"

PREEXISTING_NOTE = "(present at session start — not introduced by this session)"

LEGACY_NOTICE = (
    "Notice: this project still uses CURRENT-TODOs.md. Run /llm-dev:migrate-state "
    "to split it into CURRENT-STATE.md + CURRENT-DECISIONS.md (end-session "
    "checks those once migrated)."
)

_CHECKBOX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[[xX]\]")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]|$)")
_DONE_RE = re.compile(r"\b(?:DONE|COMPLETE|COMPLETED)\b")
_ENTRY_RE = re.compile(r"^ {0,3}#{2,4}[ \t]+D-(\d+)")
_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})")


# --------------------------------------------------------------------------- model

@dataclass
class Offence:
    file: str
    line: int | None
    rule: str
    detail: str
    text: str = ""          # fingerprint text (stripped offending line, or "")
    preexisting: bool = False

    def fingerprint(self) -> tuple[str, str, str]:
        return (self.file, self.rule, self.text)

    def to_dict(self) -> dict:
        return {"file": self.file, "line": self.line, "rule": self.rule,
                "detail": self.detail, "preexisting": self.preexisting}

    def location(self) -> str:
        return f"{self.file}:{self.line}" if self.line is not None else self.file


@dataclass
class Entry:
    heading_line: int       # 1-based
    title: str
    words: int


@dataclass
class DecisionSpan:
    number: int             # the integer after `D-` (any width)
    start: int              # 0-based index of the heading line
    end: int                # 0-based, exclusive; trailing blank lines excluded
    heading: str            # the heading line, stripped


@dataclass
class CheckResult:
    root: Path
    mode: str
    files: list[str] = field(default_factory=list)
    offences: list[Offence] = field(default_factory=list)
    budgets: dict = field(default_factory=lambda: dict(DEFAULT_BUDGETS))
    notices: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- parsing

def count_words(text: str) -> int:
    return len(text.split())


def _unfenced(lines: list[str]) -> list[bool]:
    """Per line: True when the line is outside a fenced code block (fence
    delimiter lines themselves count as fenced)."""
    out: list[bool] = []
    fence: str | None = None  # the opener run, e.g. "```" or "~~~~"
    for line in lines:
        if fence is None:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                fence = m.group(1)
                out.append(False)
            else:
                out.append(True)
            continue
        out.append(False)
        stripped = line.strip()
        ch = fence[0]
        if (stripped and set(stripped) == {ch} and len(stripped) >= len(fence)):
            fence = None
    return out


def _is_heading(line: str) -> bool:
    return _HEADING_RE.match(line) is not None


def decision_spans(text: str) -> list[DecisionSpan]:
    """Entries = a `##`–`####` heading whose text starts with `D-<digits>`,
    through the line before the next heading of any level (or EOF), trailing
    blank lines excluded. Headings inside fenced code blocks are not headings.
    Line indexes refer to `text.splitlines()`."""
    lines = text.splitlines()
    outside = _unfenced(lines)
    headings = [i for i, ln in enumerate(lines) if outside[i] and _is_heading(ln)]
    spans: list[DecisionSpan] = []
    for n, i in enumerate(headings):
        m = _ENTRY_RE.match(lines[i])
        if not m:
            continue
        end = headings[n + 1] if n + 1 < len(headings) else len(lines)
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        spans.append(DecisionSpan(number=int(m.group(1)), start=i, end=end,
                                  heading=lines[i].strip()))
    return spans


def parse_decision_entries(text: str) -> list[Entry]:
    """`decision_spans` with per-entry word counts (blank lines carry no words)."""
    lines = text.splitlines()
    return [Entry(heading_line=s.start + 1, title=s.heading,
                  words=count_words("\n".join(lines[s.start:s.end])))
            for s in decision_spans(text)]


def section_span(text: str, name: str) -> tuple[int, int] | None:
    """`(start, end)` of the first `## <name>` section (case-insensitive,
    fences ignored): `start` is the heading line's 0-based index, `end` the
    exclusive index of the next `#`/`##` heading outside a fence (or EOF).
    Deeper headings stay inside the section. None when absent."""
    lines = text.splitlines()
    outside = _unfenced(lines)
    want = name.strip().casefold()
    start = None
    for i, line in enumerate(lines):
        if not outside[i]:
            continue
        m = _HEADING_RE.match(line)
        if not m:
            continue
        level = len(m.group(1))
        if start is None:
            title = line[m.end():].strip().rstrip("#").strip()
            if level == 2 and title.casefold() == want:
                start = i
        elif level <= 2:
            return start, i
    return (start, len(lines)) if start is not None else None


def check_text(text: str, *, kind: str, filename: str, budgets: dict) -> list[Offence]:
    """All offences in one file's text. `kind` is "state" or "decisions"."""
    lines = text.splitlines()
    outside = _unfenced(lines)
    offences: list[Offence] = []
    for i, line in enumerate(lines):
        if not outside[i]:
            continue
        if _CHECKBOX_RE.match(line):
            offences.append(Offence(
                filename, i + 1, RULE_CHECKBOX,
                "ticked checkbox — delete finished tasks, never tick them",
                text=line.strip()))
        elif _is_heading(line) and _DONE_RE.search(line):
            offences.append(Offence(
                filename, i + 1, RULE_DONE_HEADING,
                "heading marks work DONE/COMPLETE — move shipped work to the "
                "CHANGELOG/handoff",
                text=line.strip()))

    if kind == "decisions":
        limit = budgets["decision_entry_words"]
        for e in parse_decision_entries(text):
            if e.words > limit:
                offences.append(Offence(
                    filename, e.heading_line, RULE_ENTRY_BUDGET,
                    f"decision entry {e.title!r} is {e.words} words (budget {limit}) "
                    f"— one line decision, one line why, details behind a link",
                    # Deviation from plan I10 ("" for budget rules): the heading
                    # identifies the entry, so a newly bloated entry is not
                    # mistaken for one that was over budget at session start.
                    text=e.title))

    words = count_words(text)
    limit = budgets["decisions_words" if kind == "decisions" else "state_words"]
    if words > limit:
        offences.append(Offence(
            filename, None, RULE_FILE_BUDGET,
            f"{words} words (budget {limit}) — trim or move history to the archive",
            text=""))
    offences.sort(key=lambda o: (o.line is None, o.line or 0))
    return offences


# --------------------------------------------------------------------------- config

def load_budgets(root: Path) -> tuple[dict, list[str]]:
    """Budgets from `<root>/.llm-dev/config.json` (optional). Returns
    `(budgets, warnings)`; never raises. Invalid JSON or a wrong shape → all
    defaults + one warning; a bad individual value → that key's default + one
    warning per key."""
    budgets = dict(DEFAULT_BUDGETS)
    path = Path(root) / CONFIG_REL
    if not path.is_file():
        return budgets, []
    where = CONFIG_REL.as_posix()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return budgets, [f"Warning: {where} is unreadable ({type(e).__name__}); "
                         f"using default state-check budgets."]
    if not isinstance(data, dict):
        return budgets, [f"Warning: {where} is not a JSON object; using default "
                         f"state-check budgets."]
    section = data.get("state_check")
    if section is None:
        return budgets, []
    if not isinstance(section, dict):
        return budgets, [f"Warning: {where} `state_check` is not an object; "
                         f"using default state-check budgets."]
    warnings: list[str] = []
    for key in DEFAULT_BUDGETS:
        if key not in section:
            continue
        value = section[key]
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            budgets[key] = value
        else:
            warnings.append(f"Warning: {where} state_check.{key}={value!r} is not a "
                            f"positive integer; using default {DEFAULT_BUDGETS[key]}.")
    return budgets, warnings


# --------------------------------------------------------------------------- project

def docs_root(start_dir: Path, archive_dir: Path | None) -> Path:
    """Where the living docs are read from (plan I2).

    The working tree the agent edits (`git rev-parse --show-toplevel` from the
    start dir) — NOT `archive_dir.parent`, which is the container root
    (container layout) or the main checkout (linked worktree). Fallback to
    `archive_dir.parent` outside git, when the start dir is the archive
    worktree itself, or when the project is a subdirectory of an enclosing
    repo (e.g. a workspace's `projects/<p>/` with its own `.archive/`).
    """
    start = Path(start_dir).resolve()
    fallback = Path(archive_dir).resolve().parent if archive_dir is not None else start
    top = _archive.worktree_toplevel(start)
    if top is None:
        return fallback
    top = top.resolve()
    if archive_dir is not None and top == Path(archive_dir).resolve():
        return fallback
    if fallback != top and fallback.is_relative_to(top):
        return fallback
    return top


def superseded_path(archive_dir: Path) -> Path:
    """Where superseded / retired decisions are archived. One helper so the
    ledger and migrate-state agree (#142 will change only this)."""
    return Path(archive_dir) / SUPERSEDED_REL


def project_name(root: Path) -> str:
    """Human project name for template placeholders: the container dir
    (container layout), the main checkout (linked worktree), else the root."""
    for probe in (_archive.container_root, _archive.main_worktree):
        try:
            found = probe(root)
        except Exception:
            found = None
        if found is not None:
            return Path(found).name
    return Path(root).name


def render_template(template: Path, name: str) -> str:
    """A project-template file with its `{{...}}` placeholders filled."""
    text = Path(template).read_text(encoding="utf-8")
    for key, value in {
        "{{PROJECT_NAME}}": name,
        "{{WORKSPACE_NAME}}": name,
        "{{TODAY_YYYY_MM_DD}}": datetime.now().strftime("%Y-%m-%d"),
    }.items():
        text = text.replace(key, value)
    return text


def project_mode(root: Path) -> str:
    root = Path(root)
    if (root / STATE_FILE).is_file():
        return MODE_MIGRATED
    if (root / LEGACY_FILE).is_file():
        return MODE_LEGACY
    return MODE_NONE


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def check_project(root: Path) -> CheckResult:
    """Run the state check for the project whose docs live at `root`."""
    root = Path(root)
    mode = project_mode(root)
    result = CheckResult(root=root, mode=mode)
    if mode == MODE_LEGACY:
        result.notices.append(LEGACY_NOTICE)
        return result
    if mode == MODE_NONE:
        return result
    result.budgets, result.warnings = load_budgets(root)
    targets = [(STATE_FILE, "state")]
    if (root / DECISIONS_FILE).is_file():
        targets.append((DECISIONS_FILE, "decisions"))
    else:
        result.notices.append(
            f"Notice: {DECISIONS_FILE} not found next to {STATE_FILE}; checking "
            f"{STATE_FILE} only. Run /llm-dev:migrate-state --scaffold to create it.")
    for name, kind in targets:
        result.files.append(name)
        result.offences.extend(check_text(_read(root / name), kind=kind,
                                          filename=name, budgets=result.budgets))
    return result


# --------------------------------------------------------------------------- baseline

def baseline(result: CheckResult) -> dict:
    """The fingerprint record init-session stores in the in-progress manifest."""
    return {"checked": True, "offences": [
        {"file": o.file, "rule": o.rule, "text": o.text} for o in result.offences]}


def mark_preexisting(offences: list[Offence], base) -> None:
    """Mark offences whose fingerprint was present at session start. Matching
    is a multiset (one baseline entry marks at most one offence). A missing or
    malformed baseline (manifest JSON is untrusted input) marks nothing."""
    if not isinstance(base, dict) or not isinstance(base.get("offences"), list):
        return
    pool: Counter = Counter()
    for item in base["offences"]:
        if not isinstance(item, dict):
            continue
        fp = (item.get("file"), item.get("rule"), item.get("text"))
        if all(isinstance(x, str) for x in fp):
            pool[fp] += 1
    for o in offences:
        fp = o.fingerprint()
        if pool[fp] > 0:
            pool[fp] -= 1
            o.preexisting = True


def format_offence_lines(offences: list[Offence]) -> list[str]:
    """Human-readable `file:line  rule  detail` lines."""
    out = []
    for o in offences:
        line = f"  {o.location()}  {o.rule}  {o.detail}"
        if o.text and o.rule != RULE_ENTRY_BUDGET:
            line += f"\n      {o.text}"
        if o.preexisting:
            line += f"\n      {PREEXISTING_NOTE}"
        out.append(line)
    return out
