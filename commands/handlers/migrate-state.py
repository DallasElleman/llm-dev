#!/usr/bin/env python3
"""Scaffold and check the living docs (#128): CURRENT-STATE.md +
CURRENT-DECISIONS.md (+ `.archive/decisions-superseded.md`).

The split of an existing CURRENT-TODOs.md is model-driven (see
commands/migrate-state.md); this handler only scaffolds missing files from the
project template (never overwriting) and runs the same state check
end-session enforces. Always exits 0; reports JSON.

Usage: python migrate-state.py [--scaffold] [--check] [--dry-run] [--project-path PATH]
       (no action flag = --check)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _archive
import _plugin
import _state_check


def _project_name(root: Path) -> str:
    """Human project name for template placeholders: the container dir
    (container layout), the main checkout (linked worktree), else the root."""
    for probe in (_archive.container_root, _archive.main_worktree):
        try:
            found = probe(root)
        except Exception:
            found = None
        if found is not None:
            return Path(found).name
    return root.name


def _render(template: Path, name: str) -> str:
    text = template.read_text(encoding="utf-8")
    for key, value in {
        "{{PROJECT_NAME}}": name,
        "{{WORKSPACE_NAME}}": name,
        "{{TODAY_YYYY_MM_DD}}": datetime.now().strftime("%Y-%m-%d"),
    }.items():
        text = text.replace(key, value)
    return text


def scaffold(root: Path, archive_dir: Path | None, template_dir: Path,
             dry_run: bool) -> dict:
    """Create the living docs (and the superseded archive) if absent. Never
    overwrites. Returns {created, existing, skipped}."""
    name = _project_name(root)
    targets = [
        (root / _state_check.STATE_FILE, template_dir / _state_check.STATE_FILE),
        (root / _state_check.DECISIONS_FILE, template_dir / _state_check.DECISIONS_FILE),
    ]
    skipped = []
    if archive_dir is not None:
        targets.append((archive_dir / _state_check.SUPERSEDED_REL,
                        template_dir / ".archive" / _state_check.SUPERSEDED_REL))
    else:
        skipped.append(f".archive/{_state_check.SUPERSEDED_REL} (no .archive/ found)")
    created, existing = [], []
    for dest, src in targets:
        if dest.exists():
            existing.append(str(dest))
            continue
        if not src.is_file():
            skipped.append(f"{dest} (template missing: {src})")
            continue
        if not dry_run:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(_render(src, name), encoding="utf-8")
        created.append(str(dest))
    return {"created": created, "existing": existing, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scaffold / check CURRENT-STATE.md + CURRENT-DECISIONS.md")
    parser.add_argument("--scaffold", action="store_true",
                        help="Create missing CURRENT-STATE.md, CURRENT-DECISIONS.md and "
                             ".archive/decisions-superseded.md from the template "
                             "(never overwrites)")
    parser.add_argument("--check", action="store_true",
                        help="Run the end-session state check and report offences "
                             "(the default when no action flag is given)")
    parser.add_argument("--dry-run", action="store_true",
                        help="With --scaffold: report what would be created, write nothing")
    parser.add_argument("--project-path", default=None, metavar="PATH",
                        help="Explicit project root (default: cwd)")
    args = parser.parse_args()
    do_check = args.check or not args.scaffold

    try:
        start = Path(args.project_path).resolve() if args.project_path else Path.cwd()
        archive_dir = _archive.resolve_archive_dir(start)
        root = _state_check.docs_root(start, archive_dir)
        report: dict = {
            "ok": True,
            "project_root": str(root),
            "archive_dir": str(archive_dir) if archive_dir else None,
        }
        if args.scaffold:
            template_dir = _plugin.plugin_root() / ".project-template"
            report["dry_run"] = args.dry_run
            report["scaffold"] = scaffold(root, archive_dir, template_dir, args.dry_run)
        result = _state_check.check_project(root)
        legacy_present = (root / _state_check.LEGACY_FILE).is_file()
        report["mode"] = result.mode
        report["legacy_present"] = legacy_present
        notices = list(result.warnings) + list(result.notices)
        if result.mode == _state_check.MODE_MIGRATED and legacy_present:
            notices.append(
                f"{_state_check.LEGACY_FILE} is still present. Once its content is "
                f"split (tasks/state → {_state_check.STATE_FILE}, decisions → "
                f"{_state_check.DECISIONS_FILE}, history → .archive/), delete it.")
        report["notices"] = notices
        if do_check:
            report["budgets"] = result.budgets
            report["files"] = result.files
            report["offences"] = [
                {**o.to_dict(), "text": o.text} for o in result.offences]
            report["ok"] = (result.mode == _state_check.MODE_MIGRATED
                            and not result.offences)
    except Exception as e:  # never crash a handler
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}))
        return 0

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
