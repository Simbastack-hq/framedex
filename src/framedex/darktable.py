"""
framedex.darktable — verified photo picks for a first darktable import.

Experimental and unreleased. Run it from source. Two steps:

    python -m framedex.darktable bind shoot.json --source /chosen/folder --out bound.json
    # review bound.json in tools/contact-sheet.html and export decisions
    python -m framedex.darktable collect bound.json decisions.json --source /chosen/folder
    python -m framedex.darktable collect bound.json decisions.json --source /chosen/folder \
        --export /new/folder --max-mib 2048

`bind` hashes every RAW frame of an fdx-cull manifest that lies in one folder
the person names and writes a new copy of the manifest that records those
identities. The contact sheet opens the copy like any manifest, so exported
decisions bind to the hashes through the browser fingerprint.

`collect` accepts only the matching non-demo version 2 decisions. It takes the
chosen frame of every picked stack, never a flag, never a RAW for a JPEG,
checks every file against its recorded hash again and by default only
previews. `--export` copies just those RAW files, each with a new minimal XMP
(rating 3 and the tag framedex-picked), into a new folder outside the source.

Guarantees: originals and existing sidecars are only read. Nothing is written
beside them, no file is ever replaced, a failed or interrupted export removes
what it created, nothing is rendered and no network or model is used. Every
file written is 0600 and the export folder 0700, whatever the umask. A path
where '..' follows a link is refused rather than resolved to another place.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from framedex.cull import MAX_ALTERNATES, MAX_ID, MAX_STACKS, MAX_TEXT, _blank, _units
from framedex.edit_eval import StrictJSONError, load_strict_json

# The RAW extensions the indexer knows (images.RAW_EXTENSIONS), lower case.
RAW_EXTENSIONS = frozenset(
    {".cr2", ".cr3", ".nef", ".arw", ".raf", ".rw2", ".orf", ".dng"}
)
BINDING_KEY = "fdx_darktable_binding"  # key added under sheet.summary
BINDING_FORMAT, BINDING_VERSION = "fdx-darktable-binding", 1
DECISIONS_FORMAT, DECISIONS_VERSION = "fdx-contact-sheet-decisions", 2
COLLECTION_FORMAT, COLLECTION_VERSION = "fdx-darktable-collection", 1
REPORT_NAME = "framedex-collection.json"  # the audit mapping in the new folder
MARKER_NAME = ".framedex-incomplete"  # present only while an export runs
MARKER_DATA = b""  # empty, so the export's peak bytes equal its finished bytes
FILE_MODE = 0o600  # every file written: private, whatever the umask
DIR_MODE = 0o700  # the export folder: private, whatever the umask
MAX_MANIFEST_BYTES = 60_000_000  # contact sheet limit on a whole-shoot manifest
MAX_DECISIONS_BYTES = 52_000_000  # contact sheet limit on a decisions file
MAX_GAPS = 100_000  # contact sheet limit on gap rows
MAX_EVIDENCE = 64  # contact sheet limit on evidence lines per stack
MAX_RAW_BYTES = 2 * 1024**3  # largest single RAW file bound or copied
DEFAULT_MAX_MIB = 2048  # default budget for one export, in MiB
FREE_RESERVE_BYTES = 512 * 1024**2  # free space left untouched on the target disk
MAX_SAFE_INT = 2**53 - 1  # largest integer the browser keeps exactly
LATEST_TIME = "+275760-09-13T00:00:00.000Z"  # longest exported_at the browser writes
CHUNK = 1024 * 1024  # bytes per read while hashing or copying
PICK_RATING = 3  # xmp:Rating for a human pick
PICK_TAG = "framedex-picked"  # dc:subject tag for a human pick
LIST_SHOWN = 20  # names shown per list in a text report
_SHA = re.compile(r"[0-9a-f]{64}")
_REASON = re.compile(r"[a-z_]{1,40}")
_ROW = re.compile(r"#[0-9]+")  # a row without an id, as the browser reads it
DECISION_KEYS = {"id", "media_type", "rank", "state", "chosen", "pinned", "second_look"}
DOC_KEYS = {"format", "version", "manifest_sha256", "demo", "exported_at", "decisions"}
CULL_KEYS = {"format", "version", "input_records", "suggested", "gaps", "sheet"}
PICK_XMP = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
    ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
    '  <rdf:Description rdf:about=""\n'
    '      xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
    '      xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
    f'      xmp:Rating="{PICK_RATING}">\n'
    f"   <dc:subject><rdf:Bag><rdf:li>{PICK_TAG}</rdf:li></rdf:Bag></dc:subject>\n"
    "  </rdf:Description>\n"
    " </rdf:RDF>\n"
    "</x:xmpmeta>\n"
).encode()


class Refused(Exception):
    """The run was refused. Nothing was written, or what was written is gone."""


# ---------------------------------------------------------------------------
# JSON in, fingerprint as the contact sheet computes it
# ---------------------------------------------------------------------------


def read_json(path: str, limit: int, what: str) -> tuple[Any, bytes]:
    """Strictly parse one JSON file of at most limit bytes. Floats and integers
    the browser cannot hold exactly are refused, so fingerprints agree."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(limit + 1)
    except OSError as e:
        raise Refused(f"the {what} cannot be read") from e
    if len(raw) > limit:
        raise Refused(f"the {what} is larger than {limit:,} bytes")
    try:
        doc = load_strict_json(io.BytesIO(raw))
    except StrictJSONError as e:
        raise Refused(f"the {what} was rejected, {e}") from None
    stack = [doc]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, float) or (
            isinstance(node, int)
            and not isinstance(node, bool)
            and abs(node) > MAX_SAFE_INT
        ):
            raise Refused(f"the {what} holds a number framedex never writes")
    return doc, raw


def canonical(value: Any) -> str:
    """The contact sheet's canonical text. Keys sort by UTF-16 code units, as
    JavaScript's default sort does, and values follow JSON.stringify."""
    if isinstance(value, list):
        return "[" + ",".join(canonical(v) for v in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value, key=lambda k: k.encode("utf-16-be", "surrogatepass"))
        return "{" + ",".join(_js(k) + ":" + canonical(value[k]) for k in keys) + "}"
    return _js(value)


def _js(value: Any) -> str:
    if value is None or isinstance(value, (bool, str)) or type(value) is int:
        return json.dumps(value, ensure_ascii=False)
    raise Refused("unsupported value in a fingerprinted document")


def fingerprint(doc: Any) -> str:
    """SHA-256 of the canonical text, equal to the browser's manifest_sha256."""
    return hashlib.sha256(canonical(doc).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Manifest checks, the contact sheet's validateCull in Python
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Stack:
    id: str
    rank: int
    members: tuple[str, ...]


@dataclass
class Sheet:
    stacks: list[Stack]
    member_of: dict[str, int]  # every frame id on the sheet -> stack index
    gap_ids: set[str]  # real ids in gaps, without #row names


def _string(v: Any, where: str, limit: int, nullable: bool = False) -> str | None:
    if v is None and nullable:
        return None
    if not isinstance(v, str) or _units(v) > limit:
        raise Refused(f"the manifest is malformed at {where}")
    return v


def check_manifest(doc: Any) -> Sheet:
    """Refuse anything the contact sheet would refuse, and floats."""
    if not isinstance(doc, dict) or doc.get("format") != "fdx-cull":
        raise Refused("expected an fdx-cull manifest")
    if type(doc.get("version")) is not int or doc["version"] != 1:
        raise Refused("only version 1 fdx-cull manifests are supported")
    if set(doc) != CULL_KEYS:
        raise Refused("the manifest has missing or unexpected fields")
    sheet = doc["sheet"]
    if not isinstance(sheet, dict) or not {
        "photos",
        "videos",
        "summary",
        "omitted",
    } <= set(sheet):
        raise Refused("the manifest sheet is malformed")
    photos = sheet["photos"]
    if not isinstance(photos, list) or not isinstance(sheet["summary"], dict):
        raise Refused("the manifest sheet is malformed")
    if sheet["videos"] != [] or sheet["omitted"] != []:
        raise Refused("a manifest lists photos only, with gaps for the rest")
    if len(photos) > MAX_STACKS:
        raise Refused("the manifest has too many stacks")
    stacks: list[Stack] = []
    member_of: dict[str, int] = {}
    for n, it in enumerate(photos):
        where = f"photo {n + 1}"
        if not isinstance(it, dict) or it.get("media_type") != "image":
            raise Refused(f"the manifest is malformed at {where}")
        ident = _string(it.get("id"), where, MAX_ID)
        if ident is None or _blank(ident):
            raise Refused(f"the manifest is malformed at {where}")
        if type(it.get("rank")) is not int or it["rank"] != n + 1:
            raise Refused(f"the manifest has a rank out of order at {where}")
        source, rating = it.get("rating_source"), it.get("rating")
        ok = (source == "none" and rating is None) or (
            source in ("editor", "model") and rating in ("keep", "review", "cull")
        )
        if (
            not ok
            or "creation_time" not in it
            or "scene" not in it
            or "group" not in it
        ):
            raise Refused(f"the manifest is malformed at {where}")
        _string(it["creation_time"], where, MAX_TEXT, True)
        _string(it["scene"], where, MAX_TEXT, True)
        group = it["group"]
        if group is not None and (
            not isinstance(group, dict)
            or not isinstance(group.get("kind"), str)
            or not isinstance(group.get("id"), str)
            or _blank(group["id"])
        ):
            raise Refused(f"the manifest has a malformed group at {where}")
        alts = it.get("alternates")
        if (
            not isinstance(alts, list)
            or len(alts) > MAX_ALTERNATES
            or (alts and group is None)
        ):
            raise Refused(f"the manifest has malformed alternates at {where}")
        for a in alts:
            if _blank(_string(a, where, MAX_ID) or ""):
                raise Refused(f"the manifest has malformed alternates at {where}")
        ev = it.get("evidence")
        if not isinstance(ev, list) or len(ev) > MAX_EVIDENCE:
            raise Refused(f"the manifest has malformed evidence at {where}")
        for e in ev:
            _string(e, where, MAX_TEXT)
        members = (ident, *alts)
        for m in members:
            if m in member_of:
                raise Refused(
                    f"a frame appears in more than one place, last at {where}"
                )
            member_of[m] = n
        stacks.append(Stack(ident, n + 1, members))
    index = {s.id: i for i, s in enumerate(stacks)}
    suggested = doc["suggested"]
    if not isinstance(suggested, list) or len(suggested) > len(stacks):
        raise Refused("the manifest suggestions are malformed")
    seen: set[int] = set()
    for s in suggested:
        i = index.get(s) if isinstance(s, str) else None
        if i is None or i in seen or photos[i]["rating"] == "cull":
            raise Refused("the manifest suggestions are malformed")
        seen.add(i)
    gaps = doc["gaps"]
    if not isinstance(gaps, list) or len(gaps) > MAX_GAPS:
        raise Refused("the manifest gaps are malformed")
    gap_ids: set[str] = set()  # real ids, for name clashes
    other: set[str] = set()  # ids of gaps other than duplicate, rows included
    dups: list[str] = []
    for g in gaps:
        if not isinstance(g, dict) or set(g) != {"id", "reason"}:
            raise Refused("the manifest gaps are malformed")
        gid = _string(g["id"], "a gap", MAX_ID)
        reason = g["reason"]
        if gid is None or _blank(gid) or not isinstance(reason, str):
            raise Refused("the manifest gaps are malformed")
        if not _REASON.fullmatch(reason):
            raise Refused("the manifest gaps are malformed")
        row = bool(_ROW.fullmatch(gid))
        if reason == "duplicate":
            dups.append(gid)
        elif gid in member_of and not row:
            raise Refused("a gap names a frame that is also on the sheet")
        else:
            other.add(gid)
        if not row:
            gap_ids.add(gid)
    if any(d not in member_of and d not in other for d in dups):
        raise Refused("a duplicate gap names an id found nowhere else")
    ir = doc["input_records"]
    if type(ir) is not int or ir != len(member_of) + len(gaps):
        raise Refused(
            "input_records does not equal the frames on the sheet plus the gaps"
        )
    if _decisions_ceiling(stacks) > MAX_DECISIONS_BYTES:
        raise Refused(
            "decisions for this manifest could be too large for the contact sheet"
        )
    return Sheet(stacks, member_of, gap_ids)


def _decisions_ceiling(stacks: list[Stack]) -> int:
    """Bytes of the largest decisions export the contact sheet allows."""
    rows = []
    for s in stacks:
        longest = max(
            s.members, key=lambda m: len(json.dumps(m, ensure_ascii=False).encode())
        )
        row = dict(
            id=s.id, media_type="image", rank=s.rank, state="unpicked", chosen=longest
        )
        rows.append({**row, "pinned": False, "second_look": False})
    doc = {
        "format": DECISIONS_FORMAT,
        "version": DECISIONS_VERSION,
        "manifest_sha256": "f" * 64,
        "demo": False,
        "exported_at": LATEST_TIME,
        "decisions": rows,
    }
    return len((json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode())


# ---------------------------------------------------------------------------
# Names and the chosen folder
# ---------------------------------------------------------------------------


def name_key(name: str) -> str:
    """Names a case-insensitive or normalizing file system could confuse share a key."""
    return unicodedata.normalize("NFC", name).casefold()


def is_raw(name: str) -> bool:
    dot = name.rfind(".")
    return dot > 0 and name[dot:].lower() in RAW_EXTENSIONS


def _display(name: str) -> str:
    """Safe to print: control characters and undecodable bytes escaped."""
    text = name.encode("utf-8", "backslashreplace").decode("utf-8")
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def place(ident: str, folders: set[str]) -> tuple[str, str | None]:
    """Where an id points. ("in", name) for an exact single-folder name or an
    exact absolute path directly inside one of folders, ("outside", None) for
    another absolute folder and ("unsupported", None) for everything else."""
    if "\\" in ident or "\x00" in ident or _ROW.fullmatch(ident):
        return "unsupported", None
    if "/" not in ident:
        name = ident
    elif ident.startswith("/"):
        parent, name = ident.rsplit("/", 1)
        parts = parent.split("/")[1:]
        if any(p in ("", ".", "..") for p in parts):
            return "unsupported", None
        if (parent or "/") not in folders:
            return (
                ("outside", None)
                if name not in ("", ".", "..")
                else ("unsupported", None)
            )
    else:
        return "unsupported", None
    if name in ("", ".", "..") or name.startswith("."):
        return "unsupported", None
    return "in", name


def _checked_path(path: str, missing: str, what: str) -> str:
    """The real path of an existing path. Refused when the path as written and
    the path the kernel resolves differ, as with '..' after a link, so a run
    never reads or writes somewhere other than the path a person reads."""
    if not path or "\x00" in path:
        raise Refused(f"the {what} path is empty or malformed")
    try:
        real = os.path.realpath(path, strict=True)
    except (OSError, RuntimeError, ValueError) as e:
        raise Refused(missing) from e
    try:
        lexical: str | None = os.path.realpath(os.path.abspath(path), strict=True)
    except (OSError, RuntimeError, ValueError):
        lexical = None
    if lexical != real:
        raise Refused(
            f"the {what} path is ambiguous because '..' follows a link. "
            "Give the path without '..'"
        )
    return real


def source_folders(source: str) -> tuple[str, set[str]]:
    """The real folder and the spellings an absolute id may use for it: the
    path as given and its real path. Nothing is guessed from volume names."""
    real = _checked_path(
        source, "the source folder does not exist or cannot be read", "source folder"
    )
    if not os.path.isdir(real):
        raise Refused("the source is not a folder")
    given = os.path.abspath(source)
    return real, {given.rstrip("/") or "/", real.rstrip("/") or "/"}


def _open_dir(path: str) -> int:
    try:
        return os.open(
            path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
        )
    except OSError as e:
        raise Refused("a folder cannot be opened") from e


@dataclass
class Folder:
    """One listing of the chosen folder, read once through a folder handle."""

    entries: dict[str, os.stat_result]
    keys: dict[str, int]

    @classmethod
    def scan(cls, dirfd: int) -> Folder:
        entries: dict[str, os.stat_result] = {}
        keys: dict[str, int] = {}
        try:
            for name in os.listdir(dirfd):
                entries[name] = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
                keys[name_key(name)] = keys.get(name_key(name), 0) + 1
        except OSError as e:
            raise Refused("the source folder cannot be listed") from e
        return cls(entries, keys)

    def problem(self, name: str) -> str | None:
        """Why name cannot be used as an exact, unambiguous regular file."""
        st = self.entries.get(name)
        if self.keys.get(name_key(name), 0) > 1:
            return "ambiguous: another entry differs only in case or Unicode form"
        if st is None:
            return (
                "missing"
                if name_key(name) not in self.keys
                else "name differs in case or Unicode form"
            )
        if stat.S_ISLNK(st.st_mode):
            return "is a symlink"
        if not stat.S_ISREG(st.st_mode):
            return "is not a regular file"
        if st.st_size == 0 or st.st_size > MAX_RAW_BYTES:
            return "is empty or larger than the size limit"
        return None


def _open_regular(
    dirfd: int, name: str, expect: os.stat_result
) -> tuple[int, os.stat_result]:
    """Open name without following links, as the same file the listing saw."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(name, flags, dir_fd=dirfd)
    except OSError as e:
        raise Refused(f"{_display(name)} cannot be opened") from e
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (
        expect.st_dev,
        expect.st_ino,
    ):
        os.close(fd)
        raise Refused(f"{_display(name)} changed while it was being checked")
    return fd, st


def _same(a: os.stat_result, b: os.stat_result) -> bool:
    return (a.st_dev, a.st_ino, a.st_size, a.st_mtime_ns) == (
        b.st_dev,
        b.st_ino,
        b.st_size,
        b.st_mtime_ns,
    )


def _read_exact(fd: int, size: int, name: str, sink: Callable[[bytes], Any]) -> None:
    """Pass exactly size bytes of fd to sink. Never reads more than size plus a
    one-byte probe, and the probe is never passed on, so a growing file is
    refused before any byte past its bound size is hashed or written."""
    left = size
    while left:
        chunk = os.read(fd, min(CHUNK, left))
        if not chunk:
            raise Refused(f"{_display(name)} changed while it was being read")
        sink(chunk)
        left -= len(chunk)
    if os.read(fd, 1):
        raise Refused(f"{_display(name)} changed while it was being read")


def hash_file(dirfd: int, name: str, expect: os.stat_result) -> tuple[int, str]:
    """(bytes, sha256) of one regular file of the listed size, refused if it
    changes meanwhile."""
    fd, before = _open_regular(dirfd, name, expect)
    h = hashlib.sha256()
    try:
        size = before.st_size
        if size != expect.st_size or not 0 < size <= MAX_RAW_BYTES:
            raise Refused(f"{_display(name)} changed while it was being read")
        _read_exact(fd, size, name, h.update)
        after = os.fstat(fd)
    except OSError as e:
        raise Refused(f"{_display(name)} could not be read") from e
    finally:
        os.close(fd)
    if not _same(before, after):
        raise Refused(f"{_display(name)} changed while it was being read")
    return size, h.hexdigest()


def _inside(path: str, folder: str) -> bool:
    """True when path (an existing folder) is folder or below it, by identity."""
    probe = path
    while True:
        try:
            if os.path.samefile(probe, folder):
                return True
        except OSError:
            pass
        up = os.path.dirname(probe)
        if up == probe:
            return False
        probe = up


def _new_target(path: str, source_real: str, what: str) -> tuple[str, int, str]:
    """(parent, open parent handle, name) of a path that must not exist,
    outside the source. The caller closes the handle."""
    if not path or "\x00" in path:
        raise Refused(f"the {what} must name a new path")
    head, name = os.path.split(path.rstrip("/") or "/")
    if name in ("", ".", ".."):
        raise Refused(f"the {what} must name a new path")
    parent = _checked_path(
        head or ".", f"the parent folder of the {what} must already exist", what
    )
    if _inside(parent, source_real):
        raise Refused(f"the {what} must be outside the source folder")
    fd = _open_dir(parent)
    try:
        if not os.path.samestat(os.fstat(fd), os.stat(parent)):
            raise Refused(
                f"the parent folder of the {what} changed while it was opened"
            )
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return parent, fd, name
        except OSError as e:
            raise Refused(f"the {what} cannot be checked") from e
        raise Refused(f"the {what} already exists. Choose a new path")
    except BaseException:
        os.close(fd)
        raise


def _write_new(dirfd: int, name: str, data: bytes) -> tuple[int, int]:
    """Create name exclusively, private to its owner, and write data.
    Returns (dev, inode)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(name, flags, FILE_MODE, dir_fd=dirfd)
    st = os.fstat(fd)
    try:
        os.fchmod(fd, FILE_MODE)  # the umask can only remove bits; set them exactly
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(name, dir_fd=dirfd)
        raise
    os.close(fd)
    return st.st_dev, st.st_ino


# ---------------------------------------------------------------------------
# Step 1: bind
# ---------------------------------------------------------------------------


@dataclass
class BindReport:
    bound: int = 0
    bytes: int = 0
    outside_source: list[str] = field(
        default_factory=list
    )  # RAW frames in other folders
    unsupported: list[str] = field(
        default_factory=list
    )  # RAW frames with ids not bound
    not_raw: int = 0  # frames on the sheet that are not RAW, never bound
    raw_in_gaps: list[str] = field(
        default_factory=list
    )  # folder RAWs named only in gaps
    unlisted: list[str] = field(
        default_factory=list
    )  # folder RAWs the manifest never names
    skipped_entries: int = 0  # hidden, linked or special entries not considered


def bind(doc: Any, source: str) -> tuple[dict[str, Any], BindReport]:
    """Return a bound copy of the manifest and what was and was not bound.
    Refuses on any ambiguity, unreadable, missing or changing RAW frame."""
    sheet = check_manifest(doc)
    if BINDING_KEY in doc["sheet"]["summary"]:
        raise Refused("this manifest is already bound. Bind the original manifest")
    real, folders = source_folders(source)
    report = BindReport()
    ids = sorted(set(sheet.member_of) | sheet.gap_ids)
    named: dict[str, str] = {}  # name key -> the one id naming a file in the folder
    wanted: list[tuple[str, str]] = []
    for ident in ids:
        where, name = place(ident, folders)
        on_sheet, raw = ident in sheet.member_of, is_raw(ident.rsplit("/", 1)[-1])
        if on_sheet and not raw:
            report.not_raw += 1
        if where == "in" and name is not None:
            other = named.setdefault(name_key(name), ident)
            if other != ident:
                raise Refused(
                    "two ids in the manifest name the same file in this folder, "
                    f"ignoring case and Unicode form: {_display(name)}"
                )
            if on_sheet and raw:
                wanted.append((ident, name))
        elif on_sheet and raw:
            target = report.outside_source if where == "outside" else report.unsupported
            target.append(ident)
    if not wanted:
        raise Refused(
            "no RAW frame on the sheet is in this folder. Ids must be bare file "
            "names or exact absolute paths directly inside the folder given"
        )
    dirfd = _open_dir(real)
    try:
        folder = Folder.scan(dirfd)
        files: dict[str, dict[str, Any]] = {}
        for ident, name in wanted:
            problem = folder.problem(name)
            if problem:
                raise Refused(f"{_display(name)} {problem}. Nothing was bound")
            size, digest = hash_file(dirfd, name, folder.entries[name])
            files[ident] = {"name": name, "bytes": size, "sha256": digest}
            report.bytes += size
        if not _same(os.fstat(dirfd), os.stat(real)):
            raise Refused("the source folder changed while it was being bound")
    finally:
        os.close(dirfd)
    report.bound = len(files)
    for name, st in sorted(folder.entries.items()):
        if name.startswith(".") or not stat.S_ISREG(st.st_mode):
            report.skipped_entries += 1
        elif is_raw(name) and name_key(name) not in named:
            report.unlisted.append(name)
        elif is_raw(name) and named[name_key(name)] not in sheet.member_of:
            report.raw_in_gaps.append(name)
    bound = copy.deepcopy(doc)
    bound["sheet"]["summary"][BINDING_KEY] = {
        "format": BINDING_FORMAT,
        "version": BINDING_VERSION,
        "manifest_sha256": fingerprint(doc),
        "files": files,
    }
    return bound, report


def write_bound(bound: dict[str, Any], out: str, source: str) -> str:
    """Write the bound manifest to a new file outside the source folder."""
    real, _ = source_folders(source)
    data = (json.dumps(bound, indent=2, ensure_ascii=False) + "\n").encode()
    if len(data) > MAX_MANIFEST_BYTES:
        raise Refused("the bound manifest would be too large for the contact sheet")
    parent, dirfd, name = _new_target(out, real, "output manifest")
    try:
        _write_new(dirfd, name, data)
        os.fsync(dirfd)
    except FileExistsError as e:
        raise Refused("the output manifest already exists. Choose a new path") from e
    except OSError as e:
        raise Refused("the output manifest could not be written") from e
    finally:
        os.close(dirfd)
    return os.path.join(parent, name)


# ---------------------------------------------------------------------------
# Step 2: collect, a preview by default
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    stack: str  # the stack's original pick
    id: str  # the chosen frame
    name: str  # its file name in the source folder and the collection
    bytes: int
    sha256: str


@dataclass
class Plan:
    manifest_sha256: str
    decisions_sha256: str
    picks: list[Pick]
    omitted: list[dict[str, str]]  # picked stacks that are not collected, with a reason
    picked: int = 0
    swapped: int = 0  # picks whose chosen frame is an alternate
    flagged_not_picked: int = 0  # second look without a pick, never collected
    source_sidecars: list[str] = field(
        default_factory=list
    )  # left in place, not copied
    verified_bytes: bool = False
    created_at: str = field(default_factory=lambda: timestamp(_utc_now()))

    def report_doc(self) -> dict[str, Any]:
        """The audit report an export writes, exactly as planned."""
        return {
            "format": COLLECTION_FORMAT,
            "version": COLLECTION_VERSION,
            "manifest_sha256": self.manifest_sha256,
            "decisions_sha256": self.decisions_sha256,
            "created_at": self.created_at,
            "xmp": {"rating": PICK_RATING, "tag": PICK_TAG},
            "files": [
                {
                    "stack": p.stack,
                    "id": p.id,
                    "name": p.name,
                    "bytes": p.bytes,
                    "sha256": p.sha256,
                    "xmp": p.name + ".xmp",
                }
                for p in self.picks
            ],
            "omitted": self.omitted,
            "source_sidecars_not_copied": self.source_sidecars,
        }

    def report_bytes(self) -> bytes:
        text = json.dumps(self.report_doc(), indent=2, ensure_ascii=False) + "\n"
        return text.encode()

    @property
    def total_bytes(self) -> int:
        """Every byte an export writes: RAW copies, XMPs, the report and the
        empty marker. The preview and the export budget use this one number."""
        if not self.picks:
            return 0
        copies = sum(p.bytes for p in self.picks) + len(PICK_XMP) * len(self.picks)
        return copies + len(self.report_bytes()) + len(MARKER_DATA)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def timestamp(when: datetime) -> str:
    """Seconds in UTC, always 25 characters (YYYY-MM-DDTHH:MM:SS+00:00), so a
    report written later has the byte size a preview counted."""
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def check_binding(doc: dict[str, Any], sheet: Sheet) -> dict[str, dict[str, Any]]:
    b = doc["sheet"]["summary"].get(BINDING_KEY)
    if b is None:
        raise Refused("this manifest is not bound. Run bind before reviewing")
    if (
        not isinstance(b, dict)
        or set(b) != {"format", "version", "manifest_sha256", "files"}
        or b["format"] != BINDING_FORMAT
        or type(b["version"]) is not int
        or b["version"] != BINDING_VERSION
        or not isinstance(b["manifest_sha256"], str)
        or not _SHA.fullmatch(b["manifest_sha256"])
        or not isinstance(b["files"], dict)
        or not b["files"]
    ):
        raise Refused("the binding in this manifest is malformed")
    keys: set[str] = set()
    for ident, f in b["files"].items():
        name = ident.rsplit("/", 1)[-1]
        if (
            ident not in sheet.member_of
            or not is_raw(name)
            or not isinstance(f, dict)
            or set(f) != {"name", "bytes", "sha256"}
            or f["name"] != name
            or type(f["bytes"]) is not int
            or not 0 < f["bytes"] <= MAX_RAW_BYTES
            or not isinstance(f["sha256"], str)
            or not _SHA.fullmatch(f["sha256"])
            or name_key(name) in keys
        ):
            raise Refused("the binding in this manifest is malformed")
        keys.add(name_key(name))
    return b["files"]


def check_decisions(obj: Any, sheet: Sheet, sha: str) -> list[dict[str, Any]]:
    """The contact sheet's parseDecisions for version 2, plus demo refusal."""
    if not isinstance(obj, dict) or obj.get("format") != DECISIONS_FORMAT:
        raise Refused("this is not a decisions file from the framedex contact sheet")
    if type(obj.get("version")) is not int or obj["version"] != DECISIONS_VERSION:
        raise Refused("only version 2 whole-shoot decisions are accepted")
    if set(obj) != DOC_KEYS:
        raise Refused("the decisions file has missing or unexpected fields")
    if obj["demo"] is not False:
        raise Refused("decisions exported from the demo are never collected")
    if obj["exported_at"] is not None and not isinstance(obj["exported_at"], str):
        raise Refused("the decisions file is malformed")
    if obj["manifest_sha256"] != sha:
        raise Refused("these decisions belong to a different or changed manifest")
    rows = obj["decisions"]
    if not isinstance(rows, list) or len(rows) != len(sheet.stacks):
        raise Refused("the decisions do not cover this manifest exactly")
    index = {s.id: i for i, s in enumerate(sheet.stacks)}
    out: list[dict[str, Any] | None] = [None] * len(rows)
    for n, d in enumerate(rows, 1):
        if not isinstance(d, dict) or set(d) != DECISION_KEYS:
            raise Refused(f"decision {n} is malformed")
        i = index.get(d["id"]) if isinstance(d["id"], str) else None
        if i is None or out[i] is not None:
            raise Refused(f"decision {n} names an unknown or repeated stack")
        s = sheet.stacks[i]
        if (
            d["media_type"] != "image"
            or type(d["rank"]) is not int
            or d["rank"] != s.rank
        ):
            raise Refused(f"decision {n} does not match its stack")
        if d["state"] not in ("picked", "unpicked"):
            raise Refused(f"decision {n} has an unknown state")
        if not isinstance(d["pinned"], bool) or (
            d["pinned"] and d["state"] != "picked"
        ):
            raise Refused(f"decision {n} has an invalid pin")
        if not isinstance(d["second_look"], bool):
            raise Refused(f"decision {n} has an invalid second look flag")
        if not isinstance(d["chosen"], str) or d["chosen"] not in s.members:
            raise Refused(f"decision {n} chooses a frame outside its stack")
        out[i] = d
    return [d for d in out if d is not None]


def plan(
    bound: Any,
    decisions: Any,
    decisions_raw: bytes,
    source: str,
    *,
    verify_bytes: bool = True,
) -> Plan:
    """Check everything and list what an export would copy. Reads only.
    With verify_bytes every selected file is hashed again now."""
    sheet = check_manifest(bound)
    files = check_binding(bound, sheet)
    sha = fingerprint(bound)
    rows = check_decisions(decisions, sheet, sha)
    result = Plan(sha, hashlib.sha256(decisions_raw).hexdigest(), [], [])
    for d in rows:
        if d["state"] != "picked":
            result.flagged_not_picked += d["second_look"]
            continue
        result.picked += 1
        result.swapped += d["chosen"] != d["id"]
        chosen = d["chosen"]
        if not is_raw(chosen.rsplit("/", 1)[-1]):
            result.omitted.append(
                {"stack": d["id"], "chosen": chosen, "reason": "not_raw"}
            )
        elif chosen not in files:
            result.omitted.append(
                {"stack": d["id"], "chosen": chosen, "reason": "unbound"}
            )
        else:
            f = files[chosen]
            result.picks.append(
                Pick(d["id"], chosen, f["name"], f["bytes"], f["sha256"])
            )
    if not result.picks:
        return result
    real, _ = source_folders(source)
    dirfd = _open_dir(real)
    try:
        folder = Folder.scan(dirfd)
        for p in result.picks:
            problem = folder.problem(p.name)
            if problem is None and folder.entries[p.name].st_size != p.bytes:
                problem = "changed size since it was bound"
            if (
                problem is None
                and verify_bytes
                and hash_file(dirfd, p.name, folder.entries[p.name])[1] != p.sha256
            ):
                problem = "changed content since it was bound, or this is another drive"
            if problem:
                raise Refused(f"{_display(p.name)} {problem}. Nothing was collected")
            stem = p.name[: p.name.rfind(".")]
            for side in (p.name + ".xmp", stem + ".xmp"):
                if folder.keys.get(name_key(side)):
                    result.source_sidecars.append(p.name)
                    break
    finally:
        os.close(dirfd)
    result.verified_bytes = verify_bytes
    return result


# ---------------------------------------------------------------------------
# Step 3: export into a new folder
# ---------------------------------------------------------------------------


def _copy_verified(
    src_dir: int,
    dst_dir: int,
    p: Pick,
    created: list[tuple[str, int, int]],
    opened: dict[str, os.stat_result],
) -> None:
    """Copy one RAW into the new folder, hashing what was copied. Records the
    identity of the source file actually read in opened."""
    try:
        expect = os.stat(p.name, dir_fd=src_dir, follow_symlinks=False)
    except OSError as e:
        raise Refused(f"{_display(p.name)} is no longer readable") from e
    sfd, before = _open_regular(src_dir, p.name, expect)
    try:
        if before.st_size != p.bytes:
            raise Refused(f"{_display(p.name)} changed size since it was bound")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        dfd = os.open(p.name, flags, FILE_MODE, dir_fd=dst_dir)
        dst = os.fstat(dfd)
        created.append((p.name, dst.st_dev, dst.st_ino))
        h = hashlib.sha256()

        def write(chunk: bytes) -> None:
            h.update(chunk)
            view = memoryview(chunk)
            while view:
                view = view[os.write(dfd, view) :]

        try:
            os.fchmod(dfd, FILE_MODE)
            _read_exact(sfd, p.bytes, p.name, write)  # never writes past p.bytes
            os.fsync(dfd)
            if os.utime in os.supports_fd:
                os.utime(dfd, ns=(before.st_atime_ns, before.st_mtime_ns))
        finally:
            os.close(dfd)
        if not _same(before, os.fstat(sfd)) or h.hexdigest() != p.sha256:
            raise Refused(
                f"{_display(p.name)} does not match its bound hash. Nothing was kept"
            )
        opened[p.name] = before
    finally:
        os.close(sfd)


def _recheck_source(
    src_dir: int,
    source: str,
    real: str,
    picks: list[Pick],
    opened: dict[str, os.stat_result],
) -> None:
    """Refuse when, since the export opened them, the source folder was
    replaced or a picked name became ambiguous or names another file than
    the one copied."""
    again, _ = source_folders(source)
    try:
        same_dir = again == real and os.path.samestat(os.fstat(src_dir), os.stat(real))
    except OSError:
        same_dir = False
    if not same_dir:
        raise Refused("the source folder changed during the export. Nothing was kept")
    folder = Folder.scan(src_dir)
    for p in picks:
        problem = folder.problem(p.name)
        if problem is None and not _same(folder.entries[p.name], opened[p.name]):
            problem = "names another file than the one copied"
        if problem:
            raise Refused(
                f"{_display(p.name)} changed during the export ({problem}). "
                "Nothing was kept"
            )


def _cleanup(dst_dir: int, created: list[tuple[str, int, int]]) -> bool:
    """Remove only files this run created. True when the folder is empty."""
    for name, dev, ino in reversed(created):
        try:
            st = os.stat(name, dir_fd=dst_dir, follow_symlinks=False)
            if (st.st_dev, st.st_ino) == (dev, ino):
                os.unlink(name, dir_fd=dst_dir)
        except OSError:
            pass
    try:
        return not os.listdir(dst_dir)
    except OSError:
        return False


def export(result: Plan, source: str, out: str, max_bytes: int) -> dict[str, Any]:
    """Copy the planned RAW files and their XMPs into a new folder and write
    the audit report. Fails closed: on any error or interruption the files
    this run created are removed again."""
    if not result.picks:
        raise Refused("nothing to collect. Pick RAW frames on the contact sheet first")
    report_doc = result.report_doc()
    report = result.report_bytes()
    need = result.total_bytes  # the same number the preview printed
    if need > max_bytes:
        raise Refused(
            f"the selection needs {need:,} bytes, over the budget of {max_bytes:,}"
        )
    real, _ = source_folders(source)
    parent, parent_fd, name = _new_target(out, real, "export folder")
    try:
        if shutil.disk_usage(parent).free < need + FREE_RESERVE_BYTES:
            raise Refused("not enough free space for the export and the safety reserve")
        os.mkdir(name, DIR_MODE, dir_fd=parent_fd)
    except BaseException as e:
        os.close(parent_fd)
        if isinstance(e, OSError):
            raise Refused(
                "the export folder could not be created as a new folder"
            ) from e
        raise
    created: list[tuple[str, int, int]] = []
    opened: dict[str, os.stat_result] = {}
    src_dir = dst_dir = -1
    try:
        nofollow = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
        dst_dir = os.open(name, nofollow, dir_fd=parent_fd)
        os.fchmod(dst_dir, DIR_MODE)  # exactly 0700, whatever the umask
        if os.listdir(dst_dir):
            raise Refused("the export folder was not empty when it was opened")
        created.append((MARKER_NAME, *_write_new(dst_dir, MARKER_NAME, MARKER_DATA)))
        src_dir = _open_dir(real)
        for p in result.picks:
            _copy_verified(src_dir, dst_dir, p, created, opened)
            xmp = p.name + ".xmp"
            created.append((xmp, *_write_new(dst_dir, xmp, PICK_XMP)))
        created.append((REPORT_NAME, *_write_new(dst_dir, REPORT_NAME, report)))
        _recheck_source(src_dir, source, real, result.picks, opened)
        os.unlink(MARKER_NAME, dir_fd=dst_dir)
        os.fsync(dst_dir)
    except BaseException as e:
        # Remove what this run created, the marker last, then the folder.
        empty = dst_dir >= 0 and _cleanup(dst_dir, created)
        if empty:
            try:
                os.rmdir(name, dir_fd=parent_fd)
            except OSError:
                empty = False
        note = (
            "The export folder was removed"
            if empty
            else "Delete the incomplete export folder"
        )
        if isinstance(e, Refused):
            raise Refused(f"{e}. {note}") from e
        if isinstance(e, OSError):
            raise Refused(f"the export failed. {note}") from e
        raise
    finally:
        for fd in (src_dir, dst_dir, parent_fd):
            if fd >= 0:
                os.close(fd)
    result.verified_bytes = True
    return report_doc


# ---------------------------------------------------------------------------
# Text reports and the command line
# ---------------------------------------------------------------------------


def _names(label: str, names: list[str]) -> list[str]:
    if not names:
        return []
    shown = [f"    {_display(n)}" for n in names[:LIST_SHOWN]]
    more = (
        [f"    and {len(names) - LIST_SHOWN} more"] if len(names) > LIST_SHOWN else []
    )
    return [f"  {label}: {len(names)}", *shown, *more]


def format_bind(r: BindReport, out: str) -> str:
    lines = [
        f"bound {r.bound} RAW frame(s), {r.bytes:,} bytes hashed",
        f"wrote {_display(out)}. Review this file on the contact sheet, not the original",
        "not bound:",
        f"  frames on the sheet that are not RAW: {r.not_raw}",
        *_names("RAW frames in another folder", r.outside_source),
        *_names("RAW frames with ids that are not supported", r.unsupported),
        *_names("RAW files in the folder named only in gaps", r.raw_in_gaps),
        *_names("RAW files in the folder the manifest never names", r.unlisted),
        f"  hidden, linked or special entries skipped: {r.skipped_entries}",
    ]
    return "\n".join(lines)


def format_plan(p: Plan, max_bytes: int, out: str | None) -> str:
    check = "hashes checked again" if p.verified_bytes else "names and sizes checked"
    lines = [
        f"picked stacks: {p.picked} ({p.swapped} with a swapped frame)",
        f"RAW files to collect: {len(p.picks)}, {p.total_bytes:,} bytes with XMPs and report, {check}",
        f"budget: {max_bytes:,} bytes, {'fits' if p.total_bytes <= max_bytes else 'OVER BUDGET'}",
        f"flagged for a second look but not picked, never collected: {p.flagged_not_picked}",
    ]
    reasons = {
        "not_raw": "picked frames that are not RAW",
        "unbound": "picked RAW frames not bound",
    }
    for code, label in reasons.items():
        lines += _names(label, [o["chosen"] for o in p.omitted if o["reason"] == code])
    lines += _names("source sidecars left in place, not copied", p.source_sidecars)
    lines += _names("files", [x.name for x in p.picks])
    if out is None:
        lines.append(
            "preview only, nothing was copied. Add --export NEW_FOLDER to copy"
        )
    else:
        lines.append(f"exported to {_display(out)}")
    return "\n".join(lines)


def _positive(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("expected a positive whole number")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m framedex.darktable",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("bind", help="hash the RAW frames of a manifest in one folder")
    b.add_argument("manifest", help="fdx-cull version 1 manifest")
    b.add_argument(
        "--source", required=True, help="the one folder holding the RAW files"
    )
    b.add_argument("--out", required=True, help="new file for the bound manifest")
    c = sub.add_parser(
        "collect", help="preview, or with --export copy, the picked RAWs"
    )
    c.add_argument("manifest", help="the bound manifest reviewed on the contact sheet")
    c.add_argument("decisions", help="version 2 decisions exported for it")
    c.add_argument(
        "--source", required=True, help="the folder holding the RAW files now"
    )
    c.add_argument("--export", metavar="NEW_FOLDER", help="copy into this new folder")
    c.add_argument(
        "--max-mib",
        type=_positive,
        default=DEFAULT_MAX_MIB,
        help=f"export budget in MiB (default {DEFAULT_MAX_MIB})",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "bind":
            doc, _ = read_json(args.manifest, MAX_MANIFEST_BYTES, "manifest")
            bound, report = bind(doc, args.source)
            print(format_bind(report, write_bound(bound, args.out, args.source)))
            return 0
        doc, _ = read_json(args.manifest, MAX_MANIFEST_BYTES, "manifest")
        dec, raw = read_json(args.decisions, MAX_DECISIONS_BYTES, "decisions file")
        budget = args.max_mib * 1024 * 1024
        result = plan(doc, dec, raw, args.source, verify_bytes=args.export is None)
        if args.export is not None:
            export(result, args.source, args.export, budget)
        print(format_plan(result, budget, args.export))
        return 0
    except Refused as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(
            "interrupted. An export removes the files it created. A folder still "
            f"holding {MARKER_NAME} is incomplete",
            file=sys.stderr,
        )
        return 130


if __name__ == "__main__":
    sys.exit(main())
