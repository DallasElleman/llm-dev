"""Per-file JSON stream store for unified-git-state.

Replaces the markdown `## Streams` table (see _registry) with one JSON file per
stream at `.archive/streams/<slug>.json`, holding only PERSISTENT fields
(name, status, last_touched, last_handoff, branch, worktree). Writes use
optimistic concurrency (captured SHA256 vs on-disk SHA256, atomic tempfile +
os.replace).

Claims are NOT stored here (0.28.0). A stream is claimed iff some session
manifest with `status: in-progress` names it; the holder is that manifest's
`session_id`. The in-progress manifest is untracked until end-session, so
claiming a stream never dirties a tracked file. Legacy `claim`/`since` keys in
a stream file are ignored on read and dropped on the next rewrite.

Stdlib only; Python 3.12+. JSON parsing is untrusted input — never raises on a
malformed file; list_streams skips-with-warning.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import _manifest

VALID_STATUSES = ("active", "paused", "archived")
_FIELDS = ("slug", "name", "status", "last_touched",
           "last_handoff", "branch", "worktree")
# Pre-0.28 stream files stored the claim; readers ignore these keys and
# migrate-archive / the next rewrite drop them.
LEGACY_CLAIM_FIELDS = ("claim", "since")


class StreamError(ValueError):
    """Raised on unknown slugs, duplicate slugs, or write-time drift."""


@dataclass
class Stream:
    slug: str
    name: str
    status: str
    last_touched: str = ""
    last_handoff: str | None = None
    branch: str | None = None
    worktree: str | None = None


@dataclass
class ClaimResult:
    claimed: bool
    previous_holder: str | None = None


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _canonical(obj: dict) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def streams_dir(archive_dir: Path) -> Path:
    return Path(archive_dir) / "streams"


def stream_path(archive_dir: Path, slug: str) -> Path:
    return streams_dir(archive_dir) / f"{slug}.json"


def _from_dict(d: dict) -> Stream:
    s = Stream(**{k: d.get(k) for k in _FIELDS})
    if s.last_touched is None:
        s.last_touched = ""
    return s


def read_stream(archive_dir: Path, slug: str) -> Stream | None:
    """Read one stream, or None if missing / malformed (never raises)."""
    p = stream_path(archive_dir, slug)
    try:
        return _from_dict(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def write_stream(archive_dir: Path, stream: Stream, *,
                 expected_sha: str | None = None) -> None:
    """Atomically write one stream file.

    If `expected_sha` is given and the on-disk file's SHA256 differs (it changed
    since the caller read it), raise StreamError so the caller can re-read and
    retry. Mirrors _registry.optimistic_write, per-file.
    """
    p = stream_path(archive_dir, stream.slug)
    p.parent.mkdir(parents=True, exist_ok=True)
    if expected_sha is not None and p.exists():
        actual = _sha256_bytes(p.read_bytes())
        if actual != expected_sha:
            raise StreamError(
                f"stream {stream.slug!r} changed between read and write; retry"
            )
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(_canonical(asdict(stream)), encoding="utf-8")
    os.replace(tmp, p)


def list_streams(archive_dir: Path) -> list[Stream]:
    """All streams, sorted by slug. Malformed files skipped-with-warning."""
    sd = streams_dir(archive_dir)
    out: list[Stream] = []
    if not sd.is_dir():
        return out
    for f in sorted(sd.glob("*.json")):
        try:
            out.append(_from_dict(json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, ValueError, TypeError):
            print(f"warning: skipping malformed stream: {f}", file=sys.stderr)
    return out


def add_stream(archive_dir: Path, slug: str, name: str, now_date: str,
               status: str = "active", branch: str | None = None,
               worktree: str | None = None) -> Stream:
    """Create a new stream file. Raises if the slug already exists."""
    if stream_path(archive_dir, slug).exists():
        raise StreamError(f"stream slug already exists: {slug!r}")
    s = Stream(slug=slug, name=name, status=status,
               last_touched=now_date, last_handoff=None,
               branch=branch, worktree=worktree)
    write_stream(archive_dir, s)
    return s


def _read_with_sha(archive_dir: Path, slug: str) -> tuple[Stream, str]:
    p = stream_path(archive_dir, slug)
    if not p.exists():
        raise StreamError(f"unknown stream slug: {slug!r}")
    raw = p.read_bytes()
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise StreamError(f"malformed stream file {p}: {e}") from e
    return _from_dict(data), _sha256_bytes(raw)


def has_legacy_claim_fields(archive_dir: Path, slug: str) -> bool:
    """True when the stream file still carries pre-0.28 `claim`/`since` keys."""
    try:
        d = json.loads(stream_path(archive_dir, slug).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and any(k in d for k in LEGACY_CLAIM_FIELDS)


def strip_legacy_claims(archive_dir: Path) -> list[str]:
    """Rewrite every stream file that still stores `claim`/`since` without
    them (migrate-archive). Returns the slugs rewritten."""
    out: list[str] = []
    for s in list_streams(archive_dir):
        if has_legacy_claim_fields(archive_dir, s.slug):
            write_stream(archive_dir, s)
            out.append(s.slug)
    return out


# --------------------------------------------------------------------------
# Claims, derived from in-progress session manifests.

def _holder_key(m: dict) -> tuple[str, str]:
    """Total order on claimants: earliest start wins, session_id breaks ties."""
    return (_manifest.normalize_ts(m.get("started_at")) or "",
            str(m.get("session_id") or ""))


def holders(archive_dir: Path, slug: str,
            manifests: list[dict] | None = None) -> list[dict]:
    """In-progress manifests naming `slug`, earliest claimant first."""
    if manifests is None:
        manifests = _manifest.iter_manifests(archive_dir)
    hs = [m for m in manifests
          if m.get("status") == _manifest.STATUS_IN_PROGRESS
          and m.get("stream") == slug and m.get("session_id")]
    return sorted(hs, key=_holder_key)


def claim_holder(archive_dir: Path, slug: str, *, exclude_session: str | None = None,
                 manifests: list[dict] | None = None) -> dict | None:
    """The manifest holding `slug` (earliest in-progress claimant), optionally
    ignoring `exclude_session`'s own manifest. None when unclaimed."""
    for m in holders(archive_dir, slug, manifests):
        if m.get("session_id") != exclude_session:
            return m
    return None


def claims(archive_dir: Path) -> dict[str, dict]:
    """slug -> holder manifest, for every claimed stream (one manifest scan)."""
    manifests = _manifest.iter_manifests(archive_dir)
    out: dict[str, dict] = {}
    for m in sorted(manifests, key=_holder_key):
        slug = m.get("stream")
        if (slug and m.get("status") == _manifest.STATUS_IN_PROGRESS
                and m.get("session_id") and slug not in out):
            out[slug] = m
    return out


def is_claimed(archive_dir: Path, slug: str) -> bool:
    return claim_holder(archive_dir, slug) is not None


def streams_held_by(archive_dir: Path, session_id: str | None) -> list[str]:
    """Slugs named by `session_id`'s in-progress manifest(s)."""
    if not session_id:
        return []
    return sorted({m["stream"] for m in _manifest.iter_manifests(archive_dir)
                   if m.get("session_id") == session_id and m.get("stream")
                   and m.get("status") == _manifest.STATUS_IN_PROGRESS})


def supersede(archive_dir: Path, slug: str, by_session_id: str,
              now_iso: str) -> list[str]:
    """Force-reclaim: mark every OTHER in-progress manifest naming `slug` as
    `superseded` (recording who took the stream, and when). Returns the
    superseded session ids. Touches only manifests (untracked while live)."""
    out: list[str] = []
    for path, m in _manifest.iter_manifest_entries(archive_dir):
        if (m.get("status") == _manifest.STATUS_IN_PROGRESS
                and m.get("stream") == slug
                and m.get("session_id") and m.get("session_id") != by_session_id):
            m["status"] = _manifest.STATUS_SUPERSEDED
            m["superseded_by"] = by_session_id
            m["superseded_at"] = now_iso
            _manifest.write_manifest(archive_dir, path.parent.name, m)
            out.append(m["session_id"])
    return out


def claim(archive_dir: Path, slug: str, session_id: str, now_iso: str,
          force: bool = False) -> ClaimResult:
    """Contention check (and, with force, takeover) for `session_id` claiming
    `slug`. Refuses a stream held by another session unless force=True, in
    which case the holder's manifest is marked superseded.

    This does NOT record the claim: the caller's in-progress manifest naming
    `slug` IS the claim, so the caller writes (or updates) that manifest next.
    Raises StreamError for an unknown slug.
    """
    if not stream_path(archive_dir, slug).exists():
        raise StreamError(f"unknown stream slug: {slug!r}")
    holder = claim_holder(archive_dir, slug, exclude_session=session_id)
    if holder is None:
        return ClaimResult(claimed=True)
    if not force:
        return ClaimResult(claimed=False, previous_holder=holder.get("session_id"))
    supersede(archive_dir, slug, by_session_id=session_id, now_iso=now_iso)
    return ClaimResult(claimed=True, previous_holder=holder.get("session_id"))


def earlier_claimant(archive_dir: Path, slug: str, session_id: str) -> dict | None:
    """Init race guard: after `session_id` wrote its in-progress manifest
    naming `slug`, return another in-progress claimant that started EARLIER
    (it wins; this session should back off), else None."""
    hs = holders(archive_dir, slug)
    mine = next((m for m in hs if m.get("session_id") == session_id), None)
    if mine is None:
        return None
    key = _holder_key(mine)
    return next((m for m in hs if m.get("session_id") != session_id
                 and _holder_key(m) < key), None)


def taken_from(archive_dir: Path, slug: str, session_id: str) -> dict | None:
    """end-session "stolen" detection. Returns the manifest of the session
    that took `slug` from `session_id`, else None. Taken means: this session's
    manifest was superseded (force-reclaim), or a NEWER in-progress manifest
    names the stream (e.g. a pre-0.28 force-claim that superseded nothing).
    """
    manifests = _manifest.iter_manifests(archive_dir)
    mine = [m for m in manifests if m.get("session_id") == session_id]
    taker_id = next((m.get("superseded_by") for m in mine
                     if m.get("superseded_by")), None)
    if taker_id:
        found = sorted((m for m in manifests if m.get("session_id") == taker_id),
                       key=_holder_key)
        return found[0] if found else {"session_id": taker_id, "started_at": None}
    my_key = min((_holder_key(m) for m in mine), default=None)
    for m in holders(archive_dir, slug, manifests):
        if m.get("session_id") == session_id:
            continue
        if my_key is None or _holder_key(m) > my_key:
            return m
    return None


def set_session_stream(archive_dir: Path, session_id: str,
                       slug: str | None) -> Path | None:
    """Point `session_id`'s in-progress manifest at `slug` (join) or at no
    stream (release). Returns the manifest path, or None if the session has
    no in-progress manifest."""
    for path, m in _manifest.iter_manifest_entries(archive_dir):
        if (m.get("session_id") == session_id
                and m.get("status") == _manifest.STATUS_IN_PROGRESS):
            m["stream"] = slug
            return _manifest.write_manifest(archive_dir, path.parent.name, m)
    return None


def touch(archive_dir: Path, slug: str, now_date: str,
          new_handoff: str | None) -> Stream:
    """end-session's persistent stream update: `last_touched` (and
    `last_handoff` when given). The rewrite drops legacy claim keys.
    Raises StreamError for an unknown slug."""
    while True:
        s, sha = _read_with_sha(archive_dir, slug)
        s.last_touched = now_date
        if new_handoff is not None:
            s.last_handoff = new_handoff
        try:
            write_stream(archive_dir, s, expected_sha=sha)
        except StreamError:
            continue
        return s


def set_status(archive_dir: Path, slug: str, new_status: str) -> None:
    """Change status. Refuses to archive a claimed stream."""
    while True:
        s, sha = _read_with_sha(archive_dir, slug)
        if new_status == "archived" and is_claimed(archive_dir, slug):
            raise StreamError(f"cannot archive a claimed stream ({slug}); release first")
        s.status = new_status
        try:
            write_stream(archive_dir, s, expected_sha=sha)
        except StreamError:
            continue
        return


def rename_stream(archive_dir: Path, old_slug: str, new_slug: str) -> None:
    """Rename a stream (file + slug field). Refuses if claimed or target exists."""
    s, _ = _read_with_sha(archive_dir, old_slug)
    if stream_path(archive_dir, new_slug).exists():
        raise StreamError(f"target slug already exists: {new_slug!r}")
    if is_claimed(archive_dir, old_slug):
        raise StreamError(f"cannot rename a claimed stream ({old_slug}); release first")
    s.slug = new_slug
    write_stream(archive_dir, s)
    os.remove(stream_path(archive_dir, old_slug))


