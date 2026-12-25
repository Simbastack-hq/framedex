"""
framedex.catalogue — search a drive's sidecar text while the drive is away.

Experimental and unreleased. Run it from source.

    python -m framedex.catalogue refresh /Volumes/SSD-A --db ~/fdx.db --label "SSD A"
    python -m framedex.catalogue search elephant "river bank" --db ~/fdx.db
    python -m framedex.catalogue list --db ~/fdx.db
    python -m framedex.catalogue verify /Volumes/SSD-A --db ~/fdx.db \\
        --drive ID --path 2024/clip.MOV
    python -m framedex.catalogue purge --db ~/fdx.db --drive ID

The catalogue is one private, size-limited SQLite file that can be deleted and
rebuilt from the sidecars at any time. A refresh replaces one drive's snapshot
in a single transaction, or changes nothing.

Guarantees: originals and sidecars are only read, links are never followed, no
network or model is used. GPS, places, faces, notes and absolute path fields
are never copied. Only a matching SHA-256 makes an original "verified". The
format and the limits are in docs/catalogue.md.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import groupby
from typing import Any, NamedTuple
from urllib.parse import quote

import yaml

from framedex.darktable import (
    LIST_SHOWN,
    Refused,
    _checked_path,
    _display,
    _inside,
    _open_dir,
    _positive,
    _read_exact,
    _same,
    name_key,
)
from framedex.edit_eval import ID_RE, load_strict_json
from framedex.parsing import (
    RATING_VALUES,
    effective_rating,
    is_group_stub,
    is_usable_path,
    is_user_rated,
)
from framedex.pipeline import SIDECAR_SUFFIX, split_frontmatter

APPLICATION_ID = 0x46445843  # "FDXC" in the SQLite header, marks our own files
SCHEMA_VERSION = 3  # SQLite user_version; any other version is refused
DEFAULT_MAX_MIB = 64  # default size limit of the whole catalogue file
DEFAULT_LIMIT = 50  # search results shown
MAX_SIDECAR_BYTES = 1024 * 1024  # a larger sidecar is skipped and reported
ROW_OVERHEAD = 200  # rough bytes per record beyond its text, for the early budget stop
MAX_PATH = 4096  # longest relative path kept
MAX_LABEL = 200  # longest drive label
SNIPPET = 160  # characters of evidence shown per line in text output
ROUNDING = 0.1  # seconds; sidecars round the clip length to one decimal

SCHEMA = """
CREATE TABLE drives (
  id TEXT PRIMARY KEY, label TEXT NOT NULL, refreshed_at TEXT NOT NULL,
  skipped INTEGER NOT NULL, duplicates INTEGER NOT NULL, bad_timings INTEGER NOT NULL
);
CREATE TABLE records (
  id INTEGER PRIMARY KEY,
  drive_id TEXT NOT NULL REFERENCES drives(id) ON DELETE CASCADE,
  relative_path TEXT NOT NULL, sidecar_sha256 TEXT NOT NULL,
  size_bytes INTEGER, original_sha256 TEXT, original_state TEXT NOT NULL,
  media_type TEXT, rating TEXT, rating_source TEXT,
  copied_assessment INTEGER NOT NULL, sampled_seconds TEXT NOT NULL,
  UNIQUE (drive_id, relative_path)
);
CREATE INDEX records_sha ON records(original_sha256);
CREATE TABLE evidence (
  id INTEGER PRIMARY KEY,
  record_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, start_s REAL, end_s REAL, text TEXT NOT NULL
);
CREATE INDEX evidence_record ON evidence(record_id);
CREATE TABLE claims (
  drive_id TEXT NOT NULL REFERENCES drives(id) ON DELETE CASCADE,
  claim TEXT NOT NULL, original_sha256 TEXT NOT NULL,
  PRIMARY KEY (drive_id, claim)
) WITHOUT ROWID;
CREATE TABLE paths (
  drive_id TEXT NOT NULL REFERENCES drives(id) ON DELETE CASCADE,
  path_sha256 TEXT NOT NULL, original_sha256 TEXT NOT NULL,
  size_bytes INTEGER, changed INTEGER NOT NULL,
  PRIMARY KEY (drive_id, path_sha256)
) WITHOUT ROWID;
"""

# "[SPEAKER_00] (00:01:05) text", the transcript line fdx writes.
_BLOCK = re.compile(r"(?:(?:\[[^\]]*\] )?\((\d+):([0-5]\d):([0-5]\d)\) )?(.+)")

VERDICTS = {
    "verified": "same bytes as the original hashed for this record",
    "different": "NOT the catalogued original, its size or content differs",
    "size_only": "NOT verified, only the size matches and no hash was recorded",
    "unknown": "NOT verified, a file is there but no size or hash was recorded",
    "missing": "no file at this path under the folder",
    "blocked": "a link, a non-file or an unreadable entry is in the way",
}


class _Skip(Exception):
    """One sidecar cannot be used. The message is the reported reason."""


@dataclass
class Record:
    path: str
    sidecar_sha: str
    size: int | None
    media_type: str | None
    rating: str | None
    rating_source: str | None
    copied: bool
    sampled: list[float]
    evidence: list[tuple[str, float | None, float | None, str]]
    bad_timings: int
    state: str = "missing"
    sha256: str | None = None


class Seen(NamedTuple):
    """The original last credited at a path. Kept until the drive is purged, while
    the sidecar is edited, skipped or gone and while the file is missing."""

    sha256: str
    size: int | None
    changed: bool  # the file there was found to be another one


@dataclass
class Scan:
    records: dict[str, Record] = field(default_factory=dict)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Paths and originals, always opened below one folder handle without links
# ---------------------------------------------------------------------------


def _safe(path: Any) -> bool:
    """A plain relative path with forward slashes that cannot leave its folder."""
    if not isinstance(path, str) or not 0 < len(path) <= MAX_PATH:
        return False
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    if "\x00" in path or "\\" in path or re.match(r"[A-Za-z]:", path):
        return False
    return all(p not in ("", ".", "..") for p in path.split("/"))


@contextlib.contextmanager
def _original(rootfd: int, path: str) -> Iterator[tuple[str, int]]:
    """("present", fd) of a regular file, else ("missing" or "blocked", -1)."""
    nofollow = os.O_RDONLY | os.O_NOFOLLOW
    fd, state = os.dup(rootfd), "present"
    try:
        *folders, name = path.split("/")
        try:
            for part, flags in [
                *((p, nofollow | os.O_DIRECTORY) for p in folders),
                (name, nofollow | os.O_NONBLOCK),
            ]:
                below = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = below
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                state = "blocked"
        except FileNotFoundError:
            state = "missing"
        except OSError:
            state = "blocked"
        yield state, fd if state == "present" else -1
    finally:
        os.close(fd)


def _hash(fd: int, name: str) -> str:
    """SHA-256 of an open file, refused if it changes meanwhile."""
    before = os.fstat(fd)
    digest = hashlib.sha256()
    _read_exact(fd, before.st_size, name, digest.update)
    if not _same(before, os.fstat(fd)):
        raise Refused(f"{_display(name)} changed while it was being read")
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# One sidecar to one record, by an explicit list of fields
# ---------------------------------------------------------------------------


def _seconds(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _timing(
    start: Any, end: Any, duration: float | None
) -> tuple[float | None, float | None, bool]:
    """(start, end, usable). An end may be unknown, a start may not. Anything
    contradictory becomes unknown rather than being repaired."""
    if start is None and end is None:
        return None, None, True
    s, e = _seconds(start), _seconds(end)
    last = s if end is None else e
    if (
        s is None
        or last is None
        or (e is not None and e <= s)
        or (duration is not None and last > duration + ROUNDING)
    ):
        return None, None, False
    return s, e, True


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    parts = split_frontmatter(text)
    if parts is None:
        raise _Skip("no frontmatter")
    try:
        if parts[0].lstrip().startswith("{"):
            fm = load_strict_json(io.StringIO(parts[0]))
        else:
            fm = yaml.safe_load(parts[0])
    except (
        yaml.YAMLError,
        ValueError,
        RecursionError,
        # PyYAML leaks these for values that do not fit their type, like !!int ""
        LookupError,
        AttributeError,
        OverflowError,
    ):
        raise _Skip("frontmatter is not valid YAML or JSON") from None
    if not isinstance(fm, dict):
        raise _Skip("frontmatter is not a mapping")
    return fm, parts[1]


def _original_path(fm: dict[str, Any], loc: str, present: Callable[[str], bool]) -> str:
    """The original's path relative to the named folder. `loc` is the sidecar's
    own path without its suffix, where fdx found the original. The stored `path`
    is relative to an unknown scan root, so it never locates a file. It only
    tells whether the sidecar still has the name of a missing original."""
    explicit = fm.get("relative_path")
    if explicit is not None:
        if not _safe(explicit):
            raise _Skip("relative_path is not a safe relative path")
        return str(explicit)
    if _safe(loc) and present(loc):
        return loc
    stored = fm.get("path")
    if not is_usable_path(stored):
        raise _Skip("no original path recorded")
    if ".." in stored.split("/"):
        raise _Skip("path leaves the folder")
    if _safe(loc) and name_key(os.path.basename(stored)) == name_key(
        os.path.basename(loc)
    ):
        return loc
    raise _Skip("no original next to the sidecar, and path alone is ambiguous")


def parse_sidecar(raw: bytes, loc: str, present: Callable[[str], bool]) -> Record:
    """Copy the allowed fields of one sidecar. Unknown fields and sections,
    which may hold notes, faces or places, are never looked at."""
    try:
        fm, body = _frontmatter(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise _Skip("not UTF-8 text") from None
    duration = _seconds(fm.get("duration_seconds")) or None
    evidence: dict[tuple[str, float | None, float | None, str], None] = {}
    bad = 0

    def add(kind: str, text: Any, start: Any = None, end: Any = None) -> None:
        nonlocal bad
        clean = (
            " ".join(text.replace("**", "").split()) if isinstance(text, str) else ""
        )
        if clean:
            try:
                clean.encode("utf-8")
            except UnicodeEncodeError:  # YAML lets "\ud800" through
                raise _Skip("text is not valid Unicode") from None
            s, e, usable = _timing(start, end, duration)
            bad += not usable
            evidence[(kind, s, e, clean)] = None

    add("description", fm.get("description"))
    keywords = fm.get("keywords")
    if isinstance(keywords, list):
        add("keywords", ", ".join(k for k in keywords if isinstance(k, str)))
    for kind in ("visual", "speech"):
        items = fm.get(kind)
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                add(kind, item.get("text"), item.get("start"), item.get("end"))
    sections: dict[str, list[str]] = {}
    lines: list[str] = []
    for line in body.split("\n"):
        if line.startswith("## "):
            lines = sections.setdefault(line[3:].strip().casefold(), [])
        else:
            lines.append(line)
    for heading, lines in sections.items():
        if heading == "description":
            add("description", "\n".join(lines))
        elif heading == "english translation":
            add("speech", "\n".join(lines))
        elif heading == "transcript" or heading.startswith("transcript ("):
            for line in lines:
                m = _BLOCK.fullmatch(line.strip())
                if m and m[4] != "[no speech detected]":
                    # A block has a start in whole seconds and no recorded end.
                    at = None
                    if m[1] and len(m[1]) < 6:
                        at = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
                    add("speech", m[4], at)

    size = fm.get("size_bytes")
    if type(size) is not int or not 0 <= size < 2**63:
        size = None
    frames = fm.get("selected_seconds")
    times = [_seconds(v) for v in (frames if isinstance(frames, list) else [frames])]
    rating = effective_rating(fm)
    rating = rating if isinstance(rating, str) and rating in RATING_VALUES else None
    media = fm.get("media_type")
    return Record(
        path=_original_path(fm, loc, present),
        sidecar_sha=hashlib.sha256(raw).hexdigest(),
        size=size,
        media_type=media if media in ("image", "video") else None,
        rating=rating,
        rating_source=None if not rating else "user" if is_user_rated(fm) else "model",
        copied=is_group_stub(fm),
        sampled=[t for t in times if t is not None],
        evidence=list(evidence),
        bad_timings=bad,
    )


# ---------------------------------------------------------------------------
# The named folder to a scan
# ---------------------------------------------------------------------------


def _read_sidecar(dirfd: int, name: str) -> bytes:
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirfd)
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise _Skip("not a regular file")
            raw = fh.read(MAX_SIDECAR_BYTES + 1)
    except OSError:
        raise _Skip("a link or unreadable, not followed") from None
    if len(raw) > MAX_SIDECAR_BYTES:
        raise _Skip(f"larger than {MAX_SIDECAR_BYTES:,} bytes")
    return raw


def _walk_failed(error: OSError) -> None:
    raise error


def scan(rootfd: int, max_bytes: int, hash_originals: bool) -> Scan:
    """Read every visible sidecar below the folder. An unreadable subfolder
    refuses the run, since its records would silently disappear."""
    out = Scan()
    conflicts: set[str] = set()
    used = 0

    def present(path: str) -> bool:
        with _original(rootfd, path) as (state, _):
            return state == "present"

    try:
        for top, dirs, files, dirfd in os.fwalk(
            ".", dir_fd=rootfd, follow_symlinks=False, onerror=_walk_failed
        ):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for d in dirs:
                mode = os.stat(d, dir_fd=dirfd, follow_symlinks=False).st_mode
                if stat.S_ISLNK(mode):
                    out.skipped.append(
                        (f"{top}/{d}"[2:], "linked folder, not followed")
                    )
            for name in sorted(files):
                if name.startswith(".") or not name.endswith(SIDECAR_SUFFIX):
                    continue
                where = f"{top}/{name}"[2:]
                try:
                    loc = where[: -len(SIDECAR_SUFFIX)]
                    rec = parse_sidecar(_read_sidecar(dirfd, name), loc, present)
                except _Skip as e:
                    out.skipped.append((where, str(e)))
                    continue
                known = out.records.get(rec.path)
                if rec.path in conflicts:
                    out.skipped.append((where, "sidecars disagree about one original"))
                elif known is None:
                    out.records[rec.path] = rec
                    used += ROW_OVERHEAD + len(rec.path.encode())
                    used += sum(len(e[3].encode()) for e in rec.evidence)
                    if used > max_bytes:
                        raise _over_budget(max_bytes)
                elif known.sidecar_sha == rec.sidecar_sha:
                    out.duplicates.append(where)
                else:
                    # Neither claim can be trusted, so neither is kept.
                    conflicts.add(rec.path)
                    del out.records[rec.path]
                    reason = "sidecars disagree about one original"
                    out.skipped += [(rec.path, reason), (where, reason)]
    except OSError as e:
        raise Refused("the folder could not be read completely") from e

    for rec in out.records.values():
        with _original(rootfd, rec.path) as (state, fd):
            rec.state = state
            if state != "present":
                continue
            size = os.fstat(fd).st_size
            if rec.size is None:
                rec.state = "size_unknown"
            elif rec.size != size:
                rec.state = "changed"  # the sidecar describes another version
                continue
            if hash_originals and size:
                try:
                    rec.sha256 = _hash(fd, rec.path)
                except Refused:
                    rec.state = "changed"
                except OSError:
                    rec.state = "blocked"
    return out


def _over_budget(max_bytes: int) -> Refused:
    return Refused(
        f"the catalogue would exceed its limit of {max_bytes:,} bytes. Nothing was "
        "changed. Raise --max-mib, purge a drive or name a smaller folder"
    )


# ---------------------------------------------------------------------------
# The catalogue file
# ---------------------------------------------------------------------------


def _db_path(path: str) -> str:
    head, name = os.path.split(path)
    if name in ("", ".", ".."):
        raise Refused("--db must name a file")
    parent = _checked_path(
        head or ".", "the folder of the catalogue does not exist", "catalogue"
    )
    return os.path.join(parent, name)


def _connect(real: str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        f"file:{quote(real)}?mode=rw", uri=True, isolation_level=None
    )
    conn.row_factory = sqlite3.Row
    for pragma in ("foreign_keys=ON", "secure_delete=ON", "temp_store=MEMORY"):
        conn.execute(f"PRAGMA {pragma}")
    return conn


def open_catalogue(path: str) -> sqlite3.Connection:
    """Open an existing catalogue. The header is checked before SQLite touches
    the file, so another program's file or database is never changed."""
    real = _db_path(path)
    try:
        if not stat.S_ISREG(os.lstat(real).st_mode):
            raise Refused("the catalogue path is a link or not a regular file")
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            head = os.read(fd, 100)
        finally:
            os.close(fd)
    except FileNotFoundError:
        raise Refused("there is no catalogue at --db. Create it with refresh") from None
    except OSError as e:
        raise Refused("the catalogue cannot be read") from e
    ours = head[:16] == b"SQLite format 3\x00" and len(head) == 100
    if not ours or int.from_bytes(head[68:72], "big") != APPLICATION_ID:
        raise Refused("--db is not a Framedex catalogue. It was left alone")
    if int.from_bytes(head[60:64], "big") != SCHEMA_VERSION:
        raise Refused(
            "the catalogue has another schema version. Delete it and refresh again"
        )
    return _connect(real)


def _create(real: str) -> sqlite3.Connection:
    if any(os.path.lexists(real + s) for s in ("-journal", "-wal", "-shm")):
        raise Refused("a leftover database file is next to the --db path")
    try:
        os.close(os.open(real, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except OSError as e:
        raise Refused("the catalogue cannot be created") from e
    try:
        conn = _connect(real)
        conn.execute("PRAGMA auto_vacuum=FULL")  # purged pages leave the file
        conn.execute(f"PRAGMA application_id={APPLICATION_ID}")
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        conn.executescript(SCHEMA)
    except BaseException:
        os.unlink(real)
        raise
    return conn


@contextlib.contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.rollback()
        raise


def _size(conn: sqlite3.Connection) -> int:
    pages, free, page = (
        int(conn.execute(f"PRAGMA {p}").fetchone()[0])
        for p in ("page_count", "freelist_count", "page_size")
    )
    return (pages - free) * page


def _drive(conn: sqlite3.Connection, drive: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM drives WHERE id=?", (drive,)).fetchone()
    if row is None:
        raise Refused("no drive with this id is in the catalogue. See list")
    assert isinstance(row, sqlite3.Row)
    return row


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------


def _agreement(old: dict[str, sqlite3.Row], new: dict[str, Record]) -> int:
    """How many old records reappear at the same path with the same sidecar
    bytes or the same hashed original. Equal names or sizes prove nothing."""
    return sum(
        r["sidecar_sha256"] == new[p].sidecar_sha
        or (r["original_sha256"] is not None and r["original_sha256"] == new[p].sha256)
        for p, r in old.items()
        if p in new
    )


def _claim(rec: Record) -> str:
    """Names "this sidecar at this path" without storing either. The catalogue
    remembers the first original hashed for it, until the drive is purged, so a
    copied, returning or repeatedly refreshed sidecar never vouches for others."""
    return hashlib.sha256(f"{rec.sidecar_sha}/{rec.path}".encode()).hexdigest()


def _path_key(path: str) -> str:
    """Names a path whose record may be gone, without storing its text."""
    return hashlib.sha256(path.encode()).hexdigest()


def _replaced(was: Seen, rec: Record) -> bool:
    """Whether the file now at this path is not the one hashed earlier."""
    if rec.sha256 is not None:
        return rec.sha256 != was.sha256
    return rec.state == "changed" or (
        rec.state == "present" and was.size not in (None, rec.size)
    )


def _records_of(conn: sqlite3.Connection, drive: str) -> dict[str, sqlite3.Row]:
    rows = conn.execute("SELECT * FROM records WHERE drive_id=?", (drive,))
    return {r["relative_path"]: r for r in rows}


def _replace(
    conn: sqlite3.Connection,
    found: Scan,
    drive: str | None,
    label: str | None,
    confirmed: bool,
) -> str:
    """Swap in one drive's records. Runs inside the caller's transaction."""
    new = found.records
    known = {r["id"]: r["label"] for r in conn.execute("SELECT * FROM drives")}
    old: dict[str, sqlite3.Row] = {}
    if drive is not None and drive in known:
        old = _records_of(conn, drive)
    elif label is None:
        raise Refused("a new drive needs --label")

    # The first original hashed for each sidecar, here (own) or on any drive.
    own: dict[str, str] = {}
    first: dict[str, str] = {}
    for owner, claim, sha in conn.execute("SELECT * FROM claims"):
        first.setdefault(claim, sha)
        if owner == drive:
            own[claim] = sha
    first |= own
    claims = {p: _claim(r) for p, r in new.items()}
    seen = {
        r["path_sha256"]: Seen(
            r["original_sha256"], r["size_bytes"], bool(r["changed"])
        )
        for r in conn.execute("SELECT * FROM paths WHERE drive_id=?", (drive,))
    }
    stale: set[str] = set()  # the sidecar was written for other bytes than the file
    wrong: list[str] = []  # needs a confirmation
    for p, rec in new.items():
        was, described = seen.get(_path_key(p)), first.get(claims[p])
        marked = was is not None and was.changed
        if described is not None and (
            rec.state == "changed" or rec.sha256 not in (None, described)
        ):
            stale.add(p)
            if not marked:
                wrong.append(p)
        elif was is not None and _replaced(was, rec):
            # An edited sidecar is a new claim, so crediting it with a new hash
            # needs its own confirmation. Without a hash an existing mark stays.
            if rec.sha256 is not None or not marked:
                wrong.append(p)
    if wrong and not confirmed:
        raise Refused(
            f"{len(wrong)} original{'s are' if len(wrong) > 1 else ' is'} not the "
            f"file hashed earlier, first {_display(min(wrong))}. This may be another "
            "drive or a copy. The old snapshot was kept. Use --confirm-identity only "
            "if you replaced the files. Unchanged sidecars then stay marked as "
            "describing the earlier file. With --hash, a sidecar that changed too is "
            "taken as written for the new file, so index that file first"
        )

    if drive is not None and drive in known:
        if not confirmed and _agreement(old, new) * 2 < len(old):
            raise Refused(
                f"only {_agreement(old, new)} of {len(old)} catalogued records match "
                "this folder, so it may be another drive. The old snapshot was kept. "
                "Use --confirm-identity if it is the right one"
            )
        label = label or known[drive]
    elif not confirmed:
        for other in known:
            theirs = _records_of(conn, other)
            if _agreement(theirs, new) * 2 >= max(len(theirs), len(new)):
                raise Refused(
                    f"this folder looks like drive {other}, already catalogued. "
                    "Refresh it with --drive, or use --confirm-identity for a copy"
                )
    drive = drive or "d-" + secrets.token_hex(6)
    conn.execute("DELETE FROM drives WHERE id=?", (drive,))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    bad = sum(r.bad_timings for r in new.values())
    conn.execute(
        "INSERT INTO drives VALUES (?,?,?,?,?,?)",
        (drive, label, now, len(found.skipped), len(found.duplicates), bad),
    )
    for rec in new.values():
        claim, key = claims[rec.path], _path_key(rec.path)
        was = seen.get(key)
        kept: Seen | None = None
        if rec.path in stale:
            kept = Seen(first[claim], rec.size, True)
            own[claim] = kept.sha256
        elif rec.sha256 is not None:  # the same file, a new one or a confirmed one
            kept = Seen(rec.sha256, rec.size, False)
            own[claim] = kept.sha256
        elif was is not None:
            # Nothing was hashed, so the earlier evidence stays. It is not recorded
            # as a claim of an edited sidecar, which may describe a new file.
            sha = first.get(claim, was.sha256)
            changed = was.changed or sha != was.sha256 or _replaced(was, rec)
            kept = Seen(sha, rec.size if claim in first else was.size, changed)
        if kept is not None:
            seen[key] = kept
            rec.sha256, rec.size = kept.sha256, kept.size
            if kept.changed:  # even while missing, until a hash settles it
                rec.state = "changed"
        if rec.state == "changed":  # a rating of other bytes is not a rating
            rec.rating = rec.rating_source = None
        row = conn.execute(
            "INSERT INTO records VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?)",
            (
                drive,
                rec.path,
                rec.sidecar_sha,
                rec.size,
                rec.sha256,
                rec.state,
                rec.media_type,
                rec.rating,
                rec.rating_source,
                rec.copied,
                json.dumps(rec.sampled),
            ),
        ).lastrowid
        conn.executemany(
            "INSERT INTO evidence VALUES (NULL,?,?,?,?,?)",
            [(row, *e) for e in rec.evidence],
        )
    conn.executemany(
        "INSERT INTO claims VALUES (?,?,?)", [(drive, c, s) for c, s in own.items()]
    )
    conn.executemany(
        "INSERT INTO paths VALUES (?,?,?,?,?)",
        [(drive, k, *s) for k, s in seen.items()],
    )
    return drive


def refresh(
    folder: str,
    db: str,
    *,
    drive: str | None = None,
    label: str | None = None,
    hash_originals: bool = False,
    confirmed: bool = False,
    max_bytes: int = DEFAULT_MAX_MIB * 1024 * 1024,
) -> dict[str, Any]:
    """Create or replace one drive's snapshot, all of it or nothing."""
    if drive is not None and not ID_RE.fullmatch(drive):
        raise Refused("a drive id has 1 to 64 letters, digits or _ . : -")
    if label is not None:
        label = " ".join(label.split())
        if not 0 < len(label) <= MAX_LABEL or "/" in label or "\\" in label:
            raise Refused("a label is a short name, not a path")
    root = _checked_path(folder, "the folder does not exist", "folder")
    real = _db_path(db)
    if _inside(os.path.dirname(real), root):
        raise Refused("keep the catalogue outside the catalogued folder")
    created = not os.path.lexists(real)
    if not created:
        open_catalogue(db).close()  # refuse a wrong file before a long scan
    rootfd = _open_dir(root)
    try:
        found = scan(rootfd, max_bytes, hash_originals)
    finally:
        os.close(rootfd)
    if not found.records:
        raise Refused(
            "no usable sidecar was found, is the drive mounted? Nothing was changed. "
            "Use purge to remove a drive"
        )
    conn = _create(real) if created else open_catalogue(db)
    try:
        page = int(conn.execute("PRAGMA page_size").fetchone()[0])
        conn.execute(f"PRAGMA max_page_count={max(1, max_bytes // page)}")
        with _transaction(conn):
            ident = _replace(conn, found, drive, label, confirmed)
            if _size(conn) > max_bytes:
                raise _over_budget(max_bytes)
        entry = next(d for d in list_drives(conn)["drives"] if d["drive_id"] == ident)
    except BaseException as e:
        conn.close()
        if created:
            os.unlink(real)
        if isinstance(e, sqlite3.OperationalError) and "full" in str(e):
            raise _over_budget(max_bytes) from e
        raise
    conn.close()
    return {
        **entry,
        "catalogue_bytes": os.stat(real).st_size,
        "skipped_sidecars": [{"path": p, "reason": r} for p, r in found.skipped],
        "duplicate_sidecars": found.duplicates,
    }


# ---------------------------------------------------------------------------
# List, purge, verify
# ---------------------------------------------------------------------------


def list_drives(conn: sqlite3.Connection) -> dict[str, Any]:
    drives = []
    for d in conn.execute("SELECT * FROM drives ORDER BY label, id"):
        rows = conn.execute(
            "SELECT original_state, original_sha256 FROM records WHERE drive_id=?",
            (d["id"],),
        ).fetchall()
        drives.append(
            {
                "drive_id": d["id"],
                "label": d["label"],
                "refreshed_at": d["refreshed_at"],
                "records": len(rows),
                "originals": dict(sorted(Counter(r[0] for r in rows).items())),
                "hashed": sum(r[1] is not None for r in rows),
                "skipped": d["skipped"],
                "duplicates": d["duplicates"],
                "unusable_timings": d["bad_timings"],
            }
        )
    return {"catalogue_bytes": _size(conn), "drives": drives}


def purge(conn: sqlite3.Connection, drive: str) -> dict[str, Any]:
    with _transaction(conn):
        label = _drive(conn, drive)["label"]
        n = conn.execute("SELECT count(*) FROM records WHERE drive_id=?", (drive,))
        removed = n.fetchone()[0]
        conn.execute("DELETE FROM drives WHERE id=?", (drive,))
    return {
        "drive_id": drive,
        "label": label,
        "removed_records": removed,
        "catalogue_bytes": _size(conn),
    }


def verify(
    conn: sqlite3.Connection, drive: str, path: str, root: str
) -> dict[str, Any]:
    """Compare one catalogued original with the file under a mounted folder.
    Only a matching SHA-256 verifies. A name, label or size never does."""
    _drive(conn, drive)
    row = conn.execute(
        "SELECT * FROM records WHERE drive_id=? AND relative_path=?", (drive, path)
    ).fetchone()
    if row is None or not _safe(path):
        raise Refused("this drive has no such path in the catalogue")
    rootfd = _open_dir(_checked_path(root, "the folder does not exist", "folder"))
    try:
        with _original(rootfd, path) as (state, fd):
            result = state
            if state == "present":
                size, sha = row["size_bytes"], row["original_sha256"]
                if size is not None and size != os.fstat(fd).st_size:
                    result = "different"
                elif sha is not None:
                    result = "verified" if _hash(fd, path) == sha else "different"
                else:
                    result = "unknown" if size is None else "size_only"
    except OSError as e:
        raise Refused("the original could not be read") from e
    finally:
        os.close(rootfd)
    return {
        "drive_id": drive,
        "relative_path": path,
        "result": result,
        "meaning": VERDICTS[result],
    }


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def shared_moments(
    per_term: list[list[tuple[float, float]]],
) -> list[tuple[float, float]]:
    """The times covered by at least one interval of every term. Intervals are
    half-open, so labels that only touch share no time."""
    events = sorted(
        (at, step, i)
        for i, spans in enumerate(per_term)
        for start, end in spans
        for at, step in ((start, 1), (end, -1))
    )
    active = [0] * len(per_term)
    out: list[tuple[float, float]] = []
    begin: float | None = None
    for at, group in groupby(events, key=lambda e: e[0]):
        for _, step, i in group:
            active[i] += step
        if all(active) and begin is None:
            begin = at
        elif not all(active) and begin is not None:
            out.append((begin, at))
            begin = None
    return out


def _pattern(term: str) -> re.Pattern[str]:
    """Matches at the start of a word. A term with other than ASCII letters
    matches anywhere, since not every script puts spaces between words."""
    folded = name_key(" ".join(term.split()))
    if not folded:
        raise Refused("a search term is empty")
    return re.compile((r"(?<![^\W_])" if folded.isascii() else "") + re.escape(folded))


def search(
    conn: sqlite3.Connection,
    terms: list[str],
    *,
    drive: str | None = None,
    rating: str | None = None,
    timed_only: bool = False,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Every term must occur in a record. Whether they occur at one time is
    answered separately in `match`, from timed evidence alone."""
    patterns = [_pattern(t) for t in terms]
    if drive is not None:
        _drive(conn, drive)
    results: list[dict[str, Any]] = []
    total = 0
    for r in conn.execute(
        "SELECT r.*, d.label FROM records r JOIN drives d ON d.id = r.drive_id "
        "WHERE r.drive_id = coalesce(?, r.drive_id) AND (? IS NULL OR r.rating = ?) "
        "ORDER BY d.label, d.id, r.relative_path",
        (drive, rating, rating),
    ):
        rows = [
            ("path", None, None, r["relative_path"]),
            *conn.execute(
                "SELECT kind, start_s, end_s, text FROM evidence WHERE record_id=? "
                "ORDER BY id",
                (r["id"],),
            ),
        ]
        folded = [name_key(e[3]) for e in rows]
        hits = [[i for i, t in enumerate(folded) if p.search(t)] for p in patterns]
        if not all(hits):
            continue
        spans = [
            [(rows[i][1], rows[i][2]) for i in h if rows[i][2] is not None]
            for h in hits
        ]
        moments = shared_moments(spans)
        if r["media_type"] == "image":
            match, moments = "still", []
        elif moments:
            match = "timed"
        else:
            match = "no_shared_time" if all(spans) else "time_unknown"
        if timed_only and match != "timed":
            continue
        total += 1
        if len(results) >= limit:
            continue
        # A changed record keeps the hash of the file it describes, not the one there.
        copies = conn.execute(
            "SELECT drive_id, relative_path FROM records "
            "WHERE original_sha256=? AND id<>? AND 'changed' NOT IN (original_state, ?) "
            "ORDER BY drive_id, relative_path",
            (r["original_sha256"], r["id"], r["original_state"]),
        )
        results.append(
            {
                "drive_id": r["drive_id"],
                "label": r["label"],
                "relative_path": r["relative_path"],
                "match": match,
                "moments": [{"start": s, "end": e} for s, e in moments],
                "evidence": [
                    dict(zip(("kind", "start", "end", "text"), rows[i], strict=True))
                    for i in sorted({i for h in hits for i in h})
                ],
                "media_type": r["media_type"],
                "rating": r["rating"],
                "rating_source": r["rating_source"],
                "copied_assessment": bool(r["copied_assessment"]),
                "sampled_seconds": json.loads(r["sampled_seconds"]),
                "original_at_refresh": r["original_state"],
                "original_hashed": r["original_sha256"] is not None,
                "same_bytes_at": [dict(c) for c in copies],
            }
        )
    incomplete = conn.execute(
        "SELECT id FROM drives WHERE skipped > 0 AND id = coalesce(?, id) ORDER BY id",
        (drive,),
    )
    return {
        "total": total,
        "incomplete_drives": [d[0] for d in incomplete],
        "results": results,
    }


# ---------------------------------------------------------------------------
# Text output and the command line
# ---------------------------------------------------------------------------


def _s(seconds: float) -> str:
    return f"{seconds:.3f}".rstrip("0").rstrip(".") + "s"


def _when(start: float | None, end: float | None) -> str:
    if start is None:
        return "time unknown"
    return f"from {_s(start)}, end unknown" if end is None else f"{_s(start)}-{_s(end)}"


def _drive_line(d: dict[str, Any]) -> str:
    states = ", ".join(f"{n} {s}" for s, n in d["originals"].items())
    return (
        f"{d['drive_id']}  {_display(d['label'])}  refreshed {d['refreshed_at']}\n"
        f"  {d['records']} records, originals at refresh: {states or 'none'}\n"
        f"  {d['hashed']} hashed, {d['skipped']} skipped, {d['duplicates']} duplicate "
        f"sidecars, {d['unusable_timings']} unusable timings"
    )


def format_refresh(r: dict[str, Any]) -> str:
    lines = [_drive_line(r), f"  catalogue size {r['catalogue_bytes']:,} bytes"]
    problems = [
        *(f"skipped {s['path']}: {s['reason']}" for s in r["skipped_sidecars"]),
        *(f"duplicate {p}" for p in r["duplicate_sidecars"]),
    ]
    lines += [f"  {_display(p)}" for p in problems[:LIST_SHOWN]]
    if len(problems) > LIST_SHOWN:
        lines.append(f"  and {len(problems) - LIST_SHOWN} more, see --json")
    return "\n".join(lines)


def format_list(r: dict[str, Any]) -> str:
    lines = [_drive_line(d) for d in r["drives"]] or ["no drives"]
    return "\n".join([*lines, f"catalogue size {r['catalogue_bytes']:,} bytes"])


def format_search(r: dict[str, Any]) -> str:
    lines = []
    for hit in r["results"]:
        when = ", ".join(_when(m["start"], m["end"]) for m in hit["moments"])
        lines.append(
            f"{hit['drive_id']}  {_display(hit['label'])}  "
            f"{_display(hit['relative_path'])}\n"
            f"  {hit['match']}{' ' + when if when else ''}, "
            f"rating {hit['rating'] or 'unknown'}, "
            f"original at refresh: {hit['original_at_refresh']}"
        )
        for e in hit["evidence"]:
            text = _display(e["text"])
            text = text[:SNIPPET] + "..." if len(text) > SNIPPET else text
            when = (
                "" if hit["match"] == "still" else f" ({_when(e['start'], e['end'])})"
            )
            lines.append(f"    {e['kind']}{when}: {text}")
        if hit["sampled_seconds"]:
            at = ", ".join(_s(t) for t in hit["sampled_seconds"])
            lines.append(f"    described from frames at {at}, not a match time")
        if hit["original_at_refresh"] == "changed":
            lines.append("    text of an earlier version, not of the file last found")
        if hit["copied_assessment"]:
            lines.append("    text copied from the group's primary frame")
        for c in hit["same_bytes_at"]:
            lines.append(
                f"    same bytes: {c['drive_id']} {_display(c['relative_path'])}"
            )
    lines.append(f"{len(r['results'])} of {r['total']} matches shown")
    if r["incomplete_drives"]:
        lines.append(
            "some sidecars were skipped, so a missing match proves nothing for: "
            + ", ".join(r["incomplete_drives"])
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m framedex.catalogue",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", required=True, help="the catalogue file")
    common.add_argument("--json", action="store_true", help="print JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("refresh", parents=[common], help="create or replace a drive")
    p.add_argument("folder", help="the folder holding the sidecars")
    p.add_argument("--drive", metavar="ID", help="the drive to replace or rebuild")
    p.add_argument("--label", help="a name for people, may change or repeat")
    p.add_argument(
        "--hash",
        action="store_true",
        help="read every original in full and record its SHA-256, needed by verify",
    )
    p.add_argument(
        "--confirm-identity",
        action="store_true",
        help="go ahead although the content suggests another drive. Never makes an "
        "unchanged sidecar describe a changed original",
    )
    p.add_argument(
        "--max-mib",
        type=_positive,
        default=DEFAULT_MAX_MIB,
        help=f"limit of the whole catalogue in MiB (default {DEFAULT_MAX_MIB})",
    )
    p = sub.add_parser("search", parents=[common], help="search without the drive")
    p.add_argument("terms", nargs="+", metavar="TERM", help="all must match")
    p.add_argument("--drive", metavar="ID")
    p.add_argument("--rating", choices=RATING_VALUES)
    p.add_argument(
        "--timed-only", action="store_true", help="only terms that share a known time"
    )
    p.add_argument("--limit", type=_positive, default=DEFAULT_LIMIT)
    sub.add_parser("list", parents=[common], help="drives, counts and size")
    p = sub.add_parser("purge", parents=[common], help="remove one drive")
    p.add_argument("--drive", metavar="ID", required=True)
    p = sub.add_parser("verify", parents=[common], help="check one original")
    p.add_argument("folder", help="the same folder, wherever it is mounted now")
    p.add_argument("--drive", metavar="ID", required=True)
    p.add_argument("--path", required=True, help="relative path from a search result")
    args = parser.parse_args(argv)
    try:
        if args.command == "refresh":
            out = refresh(
                args.folder,
                args.db,
                drive=args.drive,
                label=args.label,
                hash_originals=args.hash,
                confirmed=args.confirm_identity,
                max_bytes=args.max_mib * 1024 * 1024,
            )
            text = format_refresh(out)
        else:
            with contextlib.closing(open_catalogue(args.db)) as conn:
                if args.command == "search":
                    out = search(
                        conn,
                        args.terms,
                        drive=args.drive,
                        rating=args.rating,
                        timed_only=args.timed_only,
                        limit=args.limit,
                    )
                    text = format_search(out)
                elif args.command == "list":
                    out = list_drives(conn)
                    text = format_list(out)
                elif args.command == "purge":
                    out = purge(conn, args.drive)
                    text = (
                        f"purged {args.drive}, {out['removed_records']} records. "
                        f"Catalogue size {out['catalogue_bytes']:,} bytes"
                    )
                else:
                    out = verify(conn, args.drive, args.path, args.folder)
                    text = f"{out['result']}: {out['meaning']}"
    except Refused as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except sqlite3.Error as e:
        print(
            f"error: the catalogue is locked or damaged ({e}). Its text can be "
            "rebuilt from the sidecars",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        print("interrupted. The catalogue was not changed", file=sys.stderr)
        return 130
    print(json.dumps(out, indent=2) if args.json else text)
    return 1 if args.command == "verify" and out["result"] != "verified" else 0


if __name__ == "__main__":
    sys.exit(main())
