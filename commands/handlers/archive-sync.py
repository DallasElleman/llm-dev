#!/usr/bin/env python3
"""Commit named llm-dev archive paths, then best-effort push.

    archive-sync.py [PATH ...]

Resolves the project's archive for either layout (`_archive.resolve_archive_dir`:
the container's `.archive` worktree, or an in-place `.archive/`, including from
a linked worktree). Each PATH must lie inside that archive; it is committed
exactly (via `_archive.archive_sync` → `commit_paths`, #132), so nothing else
the user has staged and no other live session's records are swept in. With no
PATH it commits nothing and only pushes pending commits (D-005).

A PATH is resolved against the current directory; if it does not exist there
and is relative, it is tried as archive-relative (the form manifests record,
e.g. `files.handoff`). After `.resolve()` (symlinks followed) it must be inside
the archive, else the whole call is refused.

Exits 0 always; reports JSON on stdout.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import _archive

MESSAGE = "archive: manual sync"


def _confine(arg: str, cwd: Path, archive: Path) -> str | None:
    """Archive-relative POSIX path for `arg`, or None when it lies outside."""
    p = Path(arg)
    from_cwd = cwd / p  # an absolute `p` replaces cwd
    resolved = from_cwd.resolve()
    if resolved.is_relative_to(archive):
        return resolved.relative_to(archive).as_posix()
    if from_cwd.exists() or from_cwd.is_symlink() or p.is_absolute():
        return None  # a real path outside the archive (or a symlink escape)
    resolved = (archive / p).resolve()
    if resolved.is_relative_to(archive):
        return resolved.relative_to(archive).as_posix()
    return None


def _run(argv: list[str]) -> dict:
    cwd = Path.cwd()
    archive = _archive.resolve_archive_dir(cwd)
    if archive is None:
        return {"ok": False,
                "error": "no llm-dev archive found (no container .archive "
                         "worktree or in-place .archive/transcripts/)"}
    archive = archive.resolve()
    rel_paths: list[str] = []
    rejected: list[str] = []
    for arg in argv:
        rel = _confine(arg, cwd, archive)
        if rel is None:
            rejected.append(arg)
        else:
            rel_paths.append(rel)
    if rejected:
        return {"ok": False,
                "error": f"path(s) outside the archive {archive}: "
                         + ", ".join(rejected),
                "rejected": rejected}
    # The archive root, or a top-level directory every session shares
    # (sessions/, transcripts/, …), would sweep in other live sessions'
    # untracked records — the `git add -A` hazard D-005 forbids.
    shared = [a for a, r in zip(argv, rel_paths)
              if r == "." or ("/" not in r and (archive / r).is_dir())]
    if shared:
        return {"ok": False,
                "error": "refusing the archive root or a top-level archive "
                         "directory (shared by all sessions): name the files "
                         "or a deeper directory to commit",
                "rejected": shared}
    result = _archive.archive_sync(archive, rel_paths, MESSAGE)
    return {"ok": True, "archive": str(archive), "paths": rel_paths, **result}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        out = _run(argv)
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or "").strip() if isinstance(e.stderr, str) else ""
        out = {"ok": False,
               "error": f"git failed: {' '.join(map(str, e.cmd))}"
                        + (f": {detail}" if detail else "")}
    except Exception as e:  # handlers report every error as JSON, exit 0
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
