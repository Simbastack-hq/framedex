#!/usr/bin/env python3
"""
selects.py — A deterministic, read-only shortlist from `fdx-query --json`.

Reads the JSON array on stdin, never opens a path in it and never calls a
model or the network. Writes one JSON object with `photos`, `videos`,
`summary` and `omitted`. Metadata only: it cannot judge composition.

Experimental and unreleased. Installed from source as `fdx-selects`.

Usage:
    fdx-query /Volumes/SSD --json | fdx-selects
    fdx-query /Volumes/SSD --json | fdx-selects \\
        --month 2024-08 --keyword migration --photos 20 --videos 5
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import date
from pathlib import PurePath
from typing import Any

from framedex.edit_eval import StrictJSONError, load_strict_json
from framedex.parsing import RATING_VALUES, is_usable_path

DEFAULT_PHOTOS = 20  # the acceptance brief asks for 20 photographs
DEFAULT_VIDEOS = 10  # enough clips to start a short cut
# Ranking tiers, best first. An explicit editor choice outranks a model one.
TIERS = (
    ("editor", "keep"),
    ("model", "keep"),
    ("editor", "review"),
    ("model", "review"),
    ("none", None),
)
_MONTH_ARG = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
# A recorded capture time as written, no timezone conversion. A real calendar
# date, then optionally "T" or a space, HH:MM[:SS][.frac] and Z or an offset
# (+HH, +HHMM or +HH:MM, hours 00-23 and minutes 00-59).
_RECORDED_TIME = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,]\d{1,9})?)?"
    r"(?:Z|[+-](\d{2})(?::?(\d{2}))?)?)?"
)
# Most cautious first. Used to pick one row when an id repeats in the input.
_CAUTION = {"cull": 0, "review": 1, "keep": 2}


@dataclass
class _Candidate:
    ident: str
    rec: dict[str, Any]
    group: dict[str, str] | None = None
    alternates: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _identifier(rec: dict[str, Any]) -> str | None:
    """The media path, or the sidecar path for a Photos-managed asset (which
    has no `path` by design). Anything else has no trustworthy identity."""
    if is_usable_path(rec.get("path")):
        return str(rec["path"])
    if rec.get("photos_uuid") and is_usable_path(rec.get("_sidecar_path")):
        return str(rec["_sidecar_path"])
    return None


def recorded_month(rec: dict[str, Any]) -> str | None:
    """YYYY-MM from `creation_time` exactly as recorded, or None when the
    value is missing or malformed (2024-08, 2024-08-bad, 2024-08-32, +24:00)."""
    ct = rec.get("creation_time")
    m = _RECORDED_TIME.fullmatch(ct.strip()) if isinstance(ct, str) else None
    if m is None:
        return None
    year, month, day, hour, minute, second, off_h, off_m = (
        int(v) if v is not None else 0 for v in m.groups()
    )
    try:
        date(year, month, day)
    except ValueError:
        return None
    if hour > 23 or minute > 59 or second > 59 or off_h > 23 or off_m > 59:
        return None
    return f"{year:04d}-{month:02d}"


def _caution_key(rec: dict[str, Any]) -> tuple[int, int, str]:
    """Order for repeated rows of one id. Any editor cull sorts first, then the
    most cautious editor rating, then the most cautious model rating, then the
    row's canonical JSON so the choice never depends on input order."""
    user, model = rec.get("user_rating"), rec.get("rating")
    return (
        _CAUTION.get(user, 3) if isinstance(user, str) else 3,
        _CAUTION.get(model, 3) if isinstance(model, str) else 3,
        json.dumps(rec, sort_keys=True, default=str),
    )


def _rating(rec: dict[str, Any]) -> tuple[str, str | None, list[str]]:
    """(source, rating, notes). A valid user_rating is the editor's decision."""
    user = rec.get("user_rating")
    if isinstance(user, str) and user in RATING_VALUES:
        return "editor", user, []
    notes = ["invalid user_rating ignored"] if user is not None else []
    model = rec.get("rating")
    if isinstance(model, str) and model in RATING_VALUES:
        return "model", model, notes
    return "none", None, [*notes, "no valid rating, ranked last"]


def _group_id(g: Any) -> str | None:
    """The usable group id of a group block, or None. Ignores primary, so
    graph membership survives a missing or malformed primary flag."""
    gid = g.get("id") if isinstance(g, dict) else None
    if isinstance(gid, bool) or not isinstance(gid, (str, int)) or str(gid) == "":
        return None
    return str(gid)


def _valid_group(g: Any) -> bool:
    """Strict ranking eligibility: a usable id AND a boolean primary."""
    return _group_id(g) is not None and isinstance(g.get("primary"), bool)


def _incomplete(g: Any) -> bool:
    """True when a group block says it is incomplete. Any value other than an
    explicit false is treated as incomplete, the cautious reading."""
    return isinstance(g, dict) and g.get("incomplete", False) is not False


def select(
    records: list[Any],
    month: str | None = None,
    keywords: list[str] | None = None,
    n_photos: int = DEFAULT_PHOTOS,
    n_videos: int = DEFAULT_VIDEOS,
) -> dict[str, Any]:
    """Build the shortlist. Pure: no filesystem, network or model access."""
    keywords = [k.lower() for k in keywords or []]
    omitted: list[dict[str, str]] = []

    def omit(ident: str, reason: str) -> None:
        omitted.append({"id": ident, "reason": reason})

    # 1. Identity and duplicates. One row is kept per id, chosen by
    #    _caution_key, so an editor cull on any copy always wins.
    rows: dict[str, list[dict[str, Any]]] = {}
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            omit(f"#{i}", "malformed_record")
            continue
        ident = _identifier(rec)
        if ident is None:
            omit(f"#{i}", "no_identifier")
            continue
        rows.setdefault(ident, []).append(rec)
    candidates: list[_Candidate] = []
    groups: dict[tuple[str, str], list[tuple[str, dict[str, Any]]]] = {}
    dup_notes: dict[str, list[str]] = {}
    # 1a. Interrupted re-assessments, closed transitively before deduplication.
    #     A bipartite graph links each id to every folder-scoped group key that
    #     ANY copy of it names with a usable id, whether or not its primary
    #     flag is valid. Any copy carrying group.incomplete seeds its id, and
    #     everything reachable from a seed is tainted, whichever copy would
    #     later win deduplication. Breadth first, no recursion, each id and key
    #     visited once, so the walk is linear in memberships.
    id_keys: dict[str, set[tuple[str, str]]] = {}
    key_ids: dict[tuple[str, str], set[str]] = {}
    queue: deque[str] = deque()
    for ident in sorted(rows):
        parent = str(PurePath(ident).parent)
        for copy in rows[ident]:
            cgid = _group_id(copy.get("group"))
            if cgid is not None:
                key = (parent, cgid)
                id_keys.setdefault(ident, set()).add(key)
                key_ids.setdefault(key, set()).add(ident)
        if any(_incomplete(c.get("group")) for c in rows[ident]):
            queue.append(ident)
    tainted: set[str] = set(queue)
    seen_keys: set[tuple[str, str]] = set()
    while queue:
        for key in id_keys.get(queue.popleft(), ()):
            if key in seen_keys:
                continue
            seen_keys.add(key)
            for other in key_ids[key]:
                if other not in tainted:
                    tainted.add(other)
                    queue.append(other)

    for ident in sorted(rows):
        copies = sorted(rows[ident], key=_caution_key)
        rec = copies[0]
        for _ in copies[1:]:
            omit(ident, "duplicate_path")
        if len(copies) > 1:
            dup_notes[ident] = [
                f"{len(copies)} rows for this id, the most cautious was used"
            ]
        g = rec.get("group")
        if ident in tainted:
            # Once per id. The winning row holds any editor cull among copies.
            editor_cull = rec.get("user_rating") == "cull"
            omit(ident, "editor_cull" if editor_cull else "group_incomplete")
        elif g is None:
            candidates.append(_Candidate(ident, rec, notes=dup_notes.get(ident, [])))
        elif not _valid_group(g):
            editor_cull = rec.get("user_rating") == "cull"
            omit(ident, "editor_cull" if editor_cull else "malformed_group")
        else:
            # Group ids are per folder, so the same id elsewhere is another group.
            key = (str(PurePath(ident).parent), str(g["id"]))
            groups.setdefault(key, []).append((ident, rec))

    # 2. Collapse each burst or RAW/JPEG group to one pick with alternates.
    for key, members in groups.items():
        gid = key[1]
        culled = {i for i, r in members if r.get("user_rating") == "cull"}
        # Tainted ids never reach here, and every member of a tainted key is
        # itself tainted, so these groups are all complete.
        primaries = [m for m in members if m[1]["group"]["primary"]]
        if len(primaries) != 1:
            reason = "group_primary_missing" if not primaries else "group_ambiguous"
            for ident, _ in members:
                omit(ident, reason)
            continue
        kept = sorted(i for i, r in members if r.get("user_rating") == "keep")
        primary = primaries[0]
        pick = next(m for m in members if m[0] == kept[0]) if kept else primary
        if pick[0] in culled:
            for ident, _ in members:
                omit(
                    ident, "editor_cull" if ident in culled else "group_primary_culled"
                )
            continue
        for ident in sorted(culled):
            omit(ident, "editor_cull")
        kind = pick[1]["group"].get("kind")
        kind = kind if isinstance(kind, str) else "unknown"
        alts = sorted(i for i, _ in members if i != pick[0] and i not in culled)
        notes = [
            f"{kind} group {gid}: {len(alts)} alternate(s) stacked",
            *dup_notes.get(pick[0], []),
        ]
        if pick is not primary:
            notes.append("editor kept this non-primary frame, its assessment is copied")
        candidates.append(
            _Candidate(pick[0], pick[1], {"kind": kind, "id": gid}, alts, notes)
        )

    # 3. Filter, rank and limit.
    pools: dict[str, list[tuple[tuple[Any, ...], dict[str, Any]]]] = {
        "image": [],
        "video": [],
    }
    not_matching = 0
    unknown_dates = 0
    for c in candidates:
        rec, notes = c.rec, list(c.notes)
        mt = rec.get("media_type")
        if mt is None:
            mt = "video"
            notes.append("media_type missing, treated as video (legacy record)")
        elif mt not in ("image", "video"):
            omit(c.ident, "unknown_media_type")
            continue
        rec_month = recorded_month(rec)
        if rec_month is None:
            unknown_dates += 1
        if month:
            if rec_month is None:
                omit(c.ident, "unknown_date")
                continue
            if rec_month != month:
                not_matching += 1
                continue
            notes.append(f"recorded month {rec_month} matches")
        if keywords:
            have = rec.get("keywords")
            have_set = (
                {k.lower() for k in have if isinstance(k, str)}
                if isinstance(have, list)
                else set()
            )
            if not set(keywords) <= have_set:
                not_matching += 1
                continue
            notes.append("keyword(s) matched: " + ", ".join(keywords))
        source, rating, rnotes = _rating(rec)
        if rating == "cull":
            omit(c.ident, f"{source}_cull")
            continue
        notes = [
            f"{source} rated {rating}" if rating else "unrated",
            *rnotes,
            *notes,
        ]
        if rec_month is None:
            notes.append("creation time unknown, sorted last in its tier")
        ct = rec.get("creation_time")
        ct = ct.strip() if isinstance(ct, str) and ct.strip() else None
        scene = rec.get("_scene")
        item = {
            "id": c.ident,
            "media_type": mt,
            "rating": rating,
            "rating_source": source,
            "creation_time": ct,
            "scene": scene if isinstance(scene, str) and scene else None,
            "group": c.group,
            "alternates": c.alternates,
            "evidence": notes,
        }
        tier = TIERS.index((source, rating))
        pools[mt].append(((tier, rec_month is None, ct or "", c.ident), item))

    out: dict[str, Any] = {}
    summary: dict[str, Any] = {
        "baseline": "Deterministic metadata ranking. Editor keep, model keep, "
        "editor review, model review, unrated, then recorded time and id. "
        "It does not judge composition or learn taste.",
        "filters": {"month": month, "keywords": keywords},
        "input_records": len(records),
        "not_matching_filters": not_matching,
        "unknown_dates": unknown_dates,
    }
    for name, mt, limit in (
        ("photos", "image", n_photos),
        ("videos", "video", n_videos),
    ):
        ranked = [item for _, item in sorted(pools[mt], key=lambda p: p[0])]
        shown = ranked[:limit]
        for rank, item in enumerate(shown, 1):
            item["rank"] = rank
        out[name] = shown
        summary[name] = {
            "requested": limit,
            "eligible": len(ranked),
            "returned": len(shown),
            "shortfall": max(0, limit - len(ranked)),
            "not_shown_over_limit": len(ranked) - len(shown),
        }
    summary["omitted_by_reason"] = dict(
        sorted(Counter(o["reason"] for o in omitted).items())
    )
    out["summary"] = summary
    out["omitted"] = sorted(omitted, key=lambda o: (o["reason"], o["id"]))
    return out


def _nonneg(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        n = -1
    if n < 0:
        raise argparse.ArgumentTypeError(f"must be a whole number >= 0: {value!r}")
    return n


def _month(value: str) -> str:
    if not _MONTH_ARG.match(value):
        raise argparse.ArgumentTypeError(f"expected YYYY-MM: {value!r}")
    return value


def _word(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("keyword must not be blank")
    return value.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--month", type=_month, help="Recorded month, YYYY-MM.")
    parser.add_argument(
        "--keyword",
        type=_word,
        action="append",
        default=[],
        help="Exact keyword, case insensitive (repeatable; all must match).",
    )
    parser.add_argument("--photos", type=_nonneg, default=DEFAULT_PHOTOS)
    parser.add_argument("--videos", type=_nonneg, default=DEFAULT_VIDEOS)
    args = parser.parse_args(argv)
    try:
        data = load_strict_json(sys.stdin)
    except StrictJSONError as e:
        print(f"error: stdin rejected, {e}", file=sys.stderr)
        return 2
    if not isinstance(data, list):
        print("error: expected the JSON array from fdx-query --json", file=sys.stderr)
        return 2
    result = select(data, args.month, args.keyword, args.photos, args.videos)
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
