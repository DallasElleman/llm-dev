"""llm-dev archive storage core — branch-independent session records.

Bare-repo "container" layout: a project folder that is not itself a working
tree, holding `.bare/` (git database), `.archive/` (a worktree of the orphan
`llm-dev-archive` branch), and `streams/<branch>/` worktrees. Records live on
`llm-dev-archive`, reachable from any stream worktree.

Stdlib only; Python 3.12+.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence

ARCHIVE_BRANCH = "llm-dev-archive"
ARCHIVE_DIRS = ("transcripts", "session-notes", "session-handoff",
                "artifacts", "sessions", "streams")


def _git(*args: str, cwd: Path | None = None, check: bool = True,
         env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd is not None else None,
        check=check, capture_output=True, text=True, env=env,
    )


def _git_out(*args: str, cwd: Path | None = None) -> str | None:
    try:
        return _git(*args, cwd=cwd).stdout.strip()
    except subprocess.CalledProcessError:
        return None


def _seed_archive_skeleton(archive_wt: Path) -> None:
    for d in ARCHIVE_DIRS:
        sub = archive_wt / d
        sub.mkdir(parents=True, exist_ok=True)
        (sub / ".gitkeep").touch()
    ensure_archive_gitignore(archive_wt)


# The derived index is regenerated locally from manifests on init/end and is
# never committed (#81): a tracked copy is dirtied by every live session, which
# blocks `pull --rebase` in a shared archive worktree (#123). `.archive/.gitignore`
# covers both layouts (the in-place `.archive/` dir and the container's
# `.archive/` worktree root).
INDEX_REL = "transcripts/_index.md"
ARCHIVE_GITIGNORE = ".gitignore"


def ensure_archive_gitignore(archive_dir: Path) -> bool:
    """Make `<archive>/.gitignore` ignore the derived index. Returns True when
    the file was created or changed."""
    gi = Path(archive_dir) / ARCHIVE_GITIGNORE
    try:
        text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    except OSError:
        text = ""
    lines = [l.strip() for l in text.splitlines()]
    if INDEX_REL in lines or f"/{INDEX_REL}" in lines:
        return False
    prefix = text if (not text or text.endswith("\n")) else text + "\n"
    gi.write_text(prefix + INDEX_REL + "\n", encoding="utf-8")
    return True


def index_is_tracked(archive_dir: Path) -> bool:
    """True when `<archive>/transcripts/_index.md` is tracked (legacy): in
    HEAD, or in git's index. HEAD counts on its own because a 0.28–0.30
    migrate-archive left its removal staged but uncommitted."""
    archive_dir = Path(archive_dir)
    in_head = _git("cat-file", "-e", f"HEAD:./{INDEX_REL}",
                   cwd=archive_dir, check=False).returncode == 0
    return in_head or _git("ls-files", "--error-unmatch", "--", INDEX_REL,
                           cwd=archive_dir, check=False).returncode == 0


def commit_paths(repo: Path, message: str, add: Sequence[str] = (),
                 remove: Sequence[str] = ()) -> bool:
    """Commit exactly `add` (as on disk: new, modified or deleted) plus the
    untracking of `remove` (`rm --cached`; files stay on disk) — nothing else
    (#132). Paths are relative to `repo` (the git cwd, which may be a
    subdirectory such as an in-place `.archive/`).

    Builds the commit in a temporary index seeded from HEAD, so whatever the
    caller has staged (fully or partially) is neither committed nor
    disturbed. Hooks and signing run as for any `git commit`; hooks see the
    temporary index via `GIT_INDEX_FILE` (a hook that reads `.git/index`
    directly would see the caller's index instead). On success the real
    index is reset to HEAD for these paths only.

    Returns False (no commit) when the paths already match HEAD. Raises
    ValueError for an empty path list (never "everything") and
    CalledProcessError on any git failure (e.g. a mistyped or ignored path,
    a failing hook), leaving no commit and no temporary files.
    """
    add, remove = list(add), list(remove)
    if not add and not remove:
        raise ValueError("commit_paths needs explicit paths")
    repo = Path(repo)
    git_dir = _git("rev-parse", "--absolute-git-dir", cwd=repo).stdout.strip()
    # `git commit` reads these from the git dir whatever GIT_INDEX_FILE says:
    # mid-merge it would make a merge commit without the other side and end
    # the user's merge. Refuse until the operation is finished or aborted.
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                   "rebase-merge", "rebase-apply"):
        if (Path(git_dir) / marker).exists():
            raise RuntimeError(
                f"a git operation is in progress in {repo} ({marker}); finish "
                f"or abort it, then commit the archive paths")
    tmpd = tempfile.mkdtemp(prefix="llm-dev-idx.", dir=git_dir)
    env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmpd) / "index")}
    try:
        has_head = _git("rev-parse", "-q", "--verify", "HEAD", cwd=repo,
                        check=False).returncode == 0
        if has_head:
            _git("read-tree", "HEAD", cwd=repo, env=env)
        if add:
            _git("add", "-A", "--", *add, cwd=repo, env=env)
        if remove:
            _git("rm", "-q", "--cached", "--ignore-unmatch", "--", *remove,
                 cwd=repo, env=env)
        tree = _git("write-tree", cwd=repo, env=env).stdout.strip()
        if has_head and tree == _git("rev-parse", "HEAD^{tree}", cwd=repo).stdout.strip():
            return False
        _git("commit", "-q", "-m", message, cwd=repo, env=env)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)
    # Real index := HEAD for these paths only (other staged entries untouched).
    _git("reset", "-q", "--", *add, *remove, cwd=repo)
    return True


def index_untrack_paths(archive_dir: Path) -> list[str]:
    """One-time legacy migration: if the derived index is still tracked,
    ensure the ignore rule and return `[INDEX_REL]` (archive-relative) for the
    caller to pass as `commit_paths(remove=...)`. Stages nothing; the file
    stays on disk. Returns [] when the index is not tracked."""
    archive_dir = Path(archive_dir)
    if not index_is_tracked(archive_dir):
        return []
    ensure_archive_gitignore(archive_dir)
    return [INDEX_REL]


def bootstrap_greenfield(container: Path, default_branch: str = "main") -> Path:
    """Create a brand-new container with no remote.

    Layout: <container>/{.bare, .git(pointer), streams/<default_branch>, .archive}.
    `main` starts as an orphan branch (unborn repo) with one empty commit;
    `llm-dev-archive` is an orphan branch seeded with the archive skeleton.
    """
    container = Path(container)
    container.mkdir(parents=True, exist_ok=True)
    _git("init", "--bare", str(container / ".bare"))
    (container / ".git").write_text("gitdir: ./.bare\n", encoding="utf-8")

    _git("worktree", "add", "-b", default_branch,
         f"streams/{default_branch}", cwd=container)
    main_wt = container / "streams" / default_branch
    _git("commit", "--allow-empty", "-m", "Initialize project", cwd=main_wt)

    archive_wt = container / ".archive"
    _git("worktree", "add", "--orphan", "-b", ARCHIVE_BRANCH, str(archive_wt), cwd=container)
    _seed_archive_skeleton(archive_wt)
    _git("add", "-A", cwd=archive_wt)
    _git("commit", "-m", "Initialize llm-dev archive", cwd=archive_wt)
    return container


def _branch_exists(bare: Path, branch: str) -> bool:
    return _git("--git-dir", str(bare), "show-ref", "--verify", "--quiet",
                f"refs/heads/{branch}", check=False).returncode == 0


def bootstrap_from_clone(container: Path, url: str, default_branch: str = "main") -> Path:
    """Create a container by cloning an existing remote (onboarding / existing project).

    A `--bare` clone leaves an empty fetch refspec, so we set the standard one
    and fetch before materializing worktrees. If the remote has no
    `llm-dev-archive` branch yet, seed it locally.
    """
    container = Path(container)
    container.mkdir(parents=True, exist_ok=True)
    bare = container / ".bare"
    _git("clone", "--bare", url, str(bare))
    (container / ".git").write_text("gitdir: ./.bare\n", encoding="utf-8")
    _git("--git-dir", str(bare), "config", "remote.origin.fetch",
         "+refs/heads/*:refs/remotes/origin/*")
    _git("--git-dir", str(bare), "fetch", "origin")

    _git("worktree", "add", f"streams/{default_branch}", default_branch, cwd=container)

    archive_wt = container / ".archive"
    if _branch_exists(bare, ARCHIVE_BRANCH):
        _git("worktree", "add", str(archive_wt), ARCHIVE_BRANCH, cwd=container)
        # Set upstream so pull --rebase and push work without specifying remote+branch.
        _git("branch", f"--set-upstream-to=origin/{ARCHIVE_BRANCH}", ARCHIVE_BRANCH,
             cwd=archive_wt)
    else:
        _git("worktree", "add", "--orphan", "-b", ARCHIVE_BRANCH, str(archive_wt), cwd=container)
        _seed_archive_skeleton(archive_wt)
        _git("add", "-A", cwd=archive_wt)
        _git("commit", "-m", "Initialize llm-dev archive", cwd=archive_wt)
    return container


def container_root(cwd: Path) -> Path | None:
    """Return the container directory (parent of `.bare`) for any worktree under it.

    Uses the shared git common dir, so it resolves the same from `streams/<b>/`,
    `.archive/`, or the container itself. Returns None for non-container repos.
    """
    common = _git_out("rev-parse", "--git-common-dir", cwd=cwd)
    if not common:
        return None
    common_path = Path(common)
    if not common_path.is_absolute():
        common_path = (Path(cwd) / common_path).resolve()
    if common_path.name == ".bare":
        return common_path.parent
    return None


def _abs_git_path(out: str, cwd: Path) -> Path:
    """Absolute, resolved form of a path git printed relative to `cwd`."""
    p = Path(out)
    if not p.is_absolute():
        p = Path(cwd) / p
    return p.resolve()


def main_worktree(start: Path) -> Path | None:
    """Return the main checkout's root when `start` is inside a LINKED worktree
    of an in-place (non-container) repo; otherwise None.

    A linked worktree (`git worktree add`, e.g. Claude Code's EnterWorktree)
    has its own `--git-dir` (`<common>/worktrees/<name>`) distinct from
    `--git-common-dir`. Its committed copy of `.archive/` lacks the live
    session state (in-progress manifest, notes, claim), which exists only in
    the main checkout (issue #127). None for: non-git dirs, the main checkout
    itself, and the `.bare` container layout (which has its own `.archive`
    worktree and is handled by `archive_worktree`).
    """
    start = Path(start)
    git_dir = _git_out("rev-parse", "--git-dir", cwd=start)
    common = _git_out("rev-parse", "--git-common-dir", cwd=start)
    if not git_dir or not common:
        return None
    common_path = _abs_git_path(common, start)
    if _abs_git_path(git_dir, start) == common_path or common_path.name == ".bare":
        return None
    porcelain = _git_out("worktree", "list", "--porcelain", cwd=start)
    if not porcelain:
        return None
    # The first stanza is always the main worktree. A bare main repo has no
    # checkout to hold `.archive/`.
    first = porcelain.split("\n\n", 1)[0].splitlines()
    if not first or not first[0].startswith("worktree ") or "bare" in first[1:]:
        return None
    main = Path(first[0][len("worktree "):]).resolve()  # Windows: C:/x/y → Path ok
    return main if main.is_dir() else None


DRAFTS_DIRNAME = ".llm-dev-drafts"


def ensure_drafts_dir(worktree_root: Path) -> Path:
    """Create `<worktree>/.llm-dev-drafts/` with a `*` .gitignore (ignoring
    itself too), so a session confined to a linked worktree can draft its
    notes/handoff there without dirtying `git status`. end-session copies the
    drafts into the archive via `--notes-file` / `--handoff-file`."""
    d = Path(worktree_root) / DRAFTS_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n", encoding="utf-8")
    return d


def worktree_toplevel(start: Path) -> Path | None:
    """Root of the working tree containing `start` (None outside git)."""
    top = _git_out("rev-parse", "--show-toplevel", cwd=Path(start))
    return Path(top).resolve() if top else None


def archive_worktree(cwd: Path) -> Path | None:
    """Return the `.archive/` worktree path (checked out on llm-dev-archive), or None."""
    root = container_root(cwd)
    if root is None:
        return None
    aw = root / ".archive"
    if aw.is_dir() and _git_out("symbolic-ref", "--short", "HEAD", cwd=aw) == ARCHIVE_BRANCH:
        return aw.resolve()
    return None


class FileLock:
    """Cross-platform advisory lock via O_CREAT|O_EXCL.

    Serializes archive-sync invocations within one worktree. Breaks a lock
    older than `stale` seconds (a crashed holder). Raises TimeoutError if it
    cannot acquire within `timeout`.

    This is an advisory lock: under concurrent stale-break (two processes
    breaking the same expired lock at once) it does not guarantee hard mutual
    exclusion. That is acceptable here because git's own index.lock serializes
    the underlying commit operations.
    """

    def __init__(self, path: Path, timeout: float = 10.0,
                 poll: float = 0.1, stale: float = 300.0) -> None:
        self.path = Path(path)
        self.timeout = timeout
        self.poll = poll
        self.stale = stale

    def __enter__(self) -> "FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > self.stale:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                if time.time() >= deadline:
                    raise TimeoutError(f"could not acquire lock: {self.path}")
                time.sleep(self.poll)

    def __exit__(self, *exc) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def _lock_path_for(archive_dir: Path) -> Path:
    """A lock path inside the worktree's private git dir (untracked)."""
    git_dir = _git_out("rev-parse", "--git-dir", cwd=archive_dir)
    if git_dir:
        gd = Path(git_dir)
        if not gd.is_absolute():
            gd = (Path(archive_dir) / gd).resolve()
        return gd / "llm-dev-archive-sync.lock"
    return Path(archive_dir) / ".llm-dev-archive-sync.lock"


@contextmanager
def archive_session(cwd: Path) -> Iterator[Path]:
    """Yield a usable llm-dev-archive worktree path.

    Prefers the persistent container `.archive/`. Otherwise (bare CI clone,
    non-container repo) creates a temporary worktree of llm-dev-archive,
    yields it, and removes it on exit. Requires the llm-dev-archive ref to be
    reachable from `cwd`'s repository.
    """
    aw = archive_worktree(cwd)
    if aw is not None:
        yield aw
        return
    tmp = Path(tempfile.mkdtemp(prefix="llm-dev-archive-"))
    wt = (tmp / "wt").resolve()
    try:
        _git("worktree", "add", str(wt), ARCHIVE_BRANCH, cwd=cwd)
        yield wt
    finally:
        _git("worktree", "remove", "--force", str(wt), cwd=cwd, check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def archive_sync(archive_dir: Path, paths: Sequence[str], message: str,
                 push: bool = True, remove: Sequence[str] = ()) -> dict:
    """Commit exactly `paths` (+ untrack `remove`), then best-effort push.

    Paths are relative to `archive_dir` and are committed via `commit_paths`
    (#132): nothing the caller has staged is swept in. With no paths and no
    `remove` this is **push only** — it never commits, so other live
    sessions' untracked records are never picked up (D-005).

    Push runs only when the branch is ahead of its upstream; no upstream is a
    warning. On the `llm-dev-archive` branch (container / transient archive
    worktree) it is `pull --rebase` + `push`; on any other branch (in-place
    `.archive/` on the user's branch) a plain `push` — never rebase the
    user's branch.

    Lock-guarded so concurrent triggers can't collide. Returns
    {"committed": bool, "pushed": bool, "warnings": [str]}. Push failures
    (no remote / offline / non-fast-forward after rebase) are non-fatal: the
    local commit is durable and will push next time — but callers MUST surface
    `pushed: False` + warnings rather than report a sync (#123).

    Deliberately a plain `pull --rebase` (no `--autostash`): in a shared
    `.archive/` worktree, autostash would stash OTHER live sessions' files and
    a pop conflict would leave markers in their state. Live sessions never
    dirty tracked files (0.28.0), so a refusal here means real foreign dirt.
    """
    archive_dir = Path(archive_dir)
    result: dict = {"committed": False, "pushed": False, "warnings": []}
    with FileLock(_lock_path_for(archive_dir)):
        if paths or remove:
            result["committed"] = commit_paths(archive_dir, message,
                                               add=paths, remove=remove)
        if push:
            _push_if_ahead(archive_dir, result)
    return result


def _push_if_ahead(archive_dir: Path, result: dict) -> None:
    """Push `archive_dir`'s branch when it is ahead of its upstream (see
    `archive_sync`). Records `pushed` / warnings in `result`."""
    branch = _git_out("symbolic-ref", "--short", "HEAD", cwd=archive_dir)
    if _git_out("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}",
                cwd=archive_dir) is None:
        result["warnings"].append(
            f"push: no upstream configured for {branch or 'HEAD'}; not pushed")
        return
    ahead = _git_out("rev-list", "--count", "@{u}..HEAD", cwd=archive_dir)
    if not ahead or int(ahead) == 0:
        return  # nothing pending
    if branch == ARCHIVE_BRANCH:
        try:
            _git("pull", "--rebase", cwd=archive_dir)
        except subprocess.CalledProcessError as e:
            _git("rebase", "--abort", cwd=archive_dir, check=False)  # no-op if no rebase in progress
            result["warnings"].append(f"pull --rebase: {(e.stderr or '').strip()}")
            return  # local commit is durable; retry push next sync
    try:
        _git("push", cwd=archive_dir)
        result["pushed"] = True
    except subprocess.CalledProcessError as e:
        result["warnings"].append(f"push: {(e.stderr or '').strip()}")


def resolve_archive_dir(cwd: Path) -> Path | None:
    """Return the usable `.archive/` directory for either layout, or None.

    - Container layout: the `.archive/` worktree on llm-dev-archive
      (`archive_worktree`).
    - In-place layout: ascend from `cwd` for the directory whose
      `.archive/transcripts/` exists, stopping at a `CLAUDE.md` boundary so a
      parent workspace's archive is never selected for a child project (unifies
      `init-session.find_transcripts_index` + `end-session._find_archive_dir`).
    - Linked worktree of an in-place repo: the main checkout's archive
      (`main_worktree`), announced on stderr (issue #127).

    The commit mechanism remains layout-specific (chosen by callers in 2b);
    this only locates where manifests/streams/index live.
    """
    cwd = Path(cwd).resolve()

    aw = archive_worktree(cwd)
    if aw is not None:
        return aw

    # Linked worktree of an in-place repo: its `.archive/` is a stale committed
    # copy. Resolve the same relative location in the main checkout instead
    # (issue #127, silent-wrong-archive-target).
    main = main_worktree(cwd)
    if main is not None:
        target = main
        top = worktree_toplevel(cwd)
        if top is not None:
            try:
                mapped = main / cwd.relative_to(top)
                if mapped.is_dir():
                    target = mapped
            except ValueError:
                pass
        found = _walk_up_for_archive(target)
        if found is not None:
            print(f"Linked worktree detected: using archive at {found} "
                  f"(main checkout), not the worktree's committed copy.",
                  file=sys.stderr)
            return found
        local = _walk_up_for_archive(cwd)
        if local is not None:
            print(f"Warning: linked worktree detected, but the main checkout "
                  f"{main} has no .archive/transcripts/; falling back to "
                  f"{local}.", file=sys.stderr)
        return local

    return _walk_up_for_archive(cwd)


def _walk_up_for_archive(start: Path) -> Path | None:
    current = start
    while True:
        if (current / ".archive" / "transcripts").is_dir():
            return (current / ".archive").resolve()
        if (current / "CLAUDE.md").exists():
            break
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None
