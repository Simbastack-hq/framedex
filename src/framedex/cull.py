#!/usr/bin/env python3
"""
cull.py — A whole-shoot review manifest from `fdx-query --json`.

Reads the JSON array on stdin, never opens a path in it and never calls a
model or the network. Writes one `fdx-cull` envelope. Every reviewable image
stack goes in `sheet.photos`, every other input row is named in `gaps`, and
`suggested` lists the leaders the metadata baseline would show first.

Experimental and unreleased. Run from source with `python -m framedex.cull`.

Usage:
    fdx-query /Volumes/SSD --json > records.json
    python -m framedex.cull --photos 100 < records.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, deque
from pathlib import PurePath
from typing import Any

from framedex.edit_eval import StrictJSONError, load_strict_json
from framedex.selects import (
    DEFAULT_PHOTOS,
    TIERS,
    _caution_key,
    _group_id,
    _identifier,
    _incomplete,
    _nonneg,
    _rating,
    _valid_group,
    recorded_month,
)

FORMAT, VERSION = "fdx-cull", 1
MAX_STACKS = 12_000  # contact sheet limit on stacks in one manifest
MAX_ALTERNATES = 200  # contact sheet limit on alternates under one stack
MAX_ID = 4096  # longest id or group id the contact sheet accepts, UTF-16 units
MAX_TEXT = 8000  # longest scene or time text the contact sheet accepts, UTF-16 units
MAX_KIND = 200  # longest group kind kept, so every evidence line stays short
# The exact fdx-selects note the contact sheet reads as "assessment copied".
COPIED = "editor kept this non-primary frame, its assessment is copied"
# Characters JavaScript String.prototype.trim removes, so blank means blank there.
_JS_SPACE = (
    "\t\n\v\f\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007"
    "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
# Rank order: the selects tiers, then earlier rejects last so they stay visible.
CULL_TIERS = (*TIERS, ("editor", "cull"), ("model", "cull"))


def _units(value: str) -> int:
    """Length as the browser counts it, in UTF-16 code units."""
    return len(value.encode("utf-16-le", "surrogatepass")) // 2


def _blank(value: str) -> bool:
    return not value.strip(_JS_SPACE)


def _text(value: Any) -> str | None:
    ok = isinstance(value, str) and value and _units(value) <= MAX_TEXT
    return value if ok else None


def _kind(value: Any) -> str:
    ok = isinstance(value, str) and not _blank(value) and _units(value) <= MAX_KIND
    return value if ok else "unknown"


def _bad_id(value: str) -> bool:
    """True when the contact sheet would refuse this id or group id."""
    return _blank(value) or _units(value) > MAX_ID


def _copied_note(source: str) -> str:
    """Evidence for a rejected non-primary frame listed on its own. Its
    assessment fields were copied from the group primary when it was indexed."""
    if source == "editor":
        return (
            "editor rejected this non-primary frame, its other assessment fields "
            "are copied from the group primary, scene dropped"
        )
    return (
        "non-primary frame, its model rating and assessment are copied from "
        "the group primary, not assessed on this frame, scene dropped"
    )


def build(records: list[Any], n_photos: int = DEFAULT_PHOTOS) -> dict[str, Any]:
    """Build the manifest. Pure: no filesystem, network or model access."""
    gaps: list[dict[str, str]] = []

    def gap(ident: str, reason: str) -> None:
        gaps.append({"id": ident, "reason": reason})

    def gap_or_cull(ident: str, rec: dict[str, Any], reason: str) -> None:
        # An editor cull that cannot be stacked stays findable by name.
        gap(ident, "editor_cull" if rec.get("user_rating") == "cull" else reason)

    # 1. Identity. Every row lands in exactly one id bucket or one gap.
    rows: dict[str, list[dict[str, Any]]] = {}
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            gap(f"#{i}", "malformed_record")
            continue
        ident = _identifier(rec)
        if ident is None or _blank(ident):
            gap(f"#{i}", "no_identifier")
        elif _units(ident) > MAX_ID:
            gap(f"#{i}", "id_too_long")
        else:
            rows.setdefault(ident, []).append(rec)

    # 2. Interrupted groups, closed over every copy before deduplication, as in
    #    fdx-selects, so a repeated row cannot hide an incomplete membership.
    id_keys: dict[str, set[tuple[str, str]]] = {}
    key_ids: dict[tuple[str, str], set[str]] = {}
    queue: deque[str] = deque()
    for ident in sorted(rows):
        parent = str(PurePath(ident).parent)
        for copy in rows[ident]:
            cgid = _group_id(copy.get("group"))
            if cgid is not None:
                id_keys.setdefault(ident, set()).add((parent, cgid))
                key_ids.setdefault((parent, cgid), set()).add(ident)
        if any(_incomplete(c.get("group")) for c in rows[ident]):
            queue.append(ident)
    tainted: set[str] = set(queue)
    seen: set[tuple[str, str]] = set()
    while queue:
        for key in id_keys.get(queue.popleft(), ()):
            if key not in seen:
                seen.add(key)
                fresh = key_ids[key] - tainted
                tainted |= fresh
                queue.extend(sorted(fresh))

    # 3. One row per id, the most cautious, then per-row eligibility.
    singles: list[tuple[str, dict[str, Any]]] = []
    groups: dict[tuple[str, str], list[tuple[str, dict[str, Any]]]] = {}
    dup_notes: dict[str, str] = {}
    for ident in sorted(rows):
        copies = rows[ident]
        if len(copies) > 1:
            copies = sorted(copies, key=_caution_key)
            dup_notes[ident] = f"{len(copies)} rows for this id, most cautious used"
            for _ in copies[1:]:
                gap(ident, "duplicate")
        rec, g = copies[0], copies[0].get("group")
        if ident in tainted:
            gap_or_cull(ident, rec, "group_incomplete")
        elif rec.get("media_type") != "image":
            known = rec.get("media_type") in (None, "video")
            gap(ident, "non_image" if known else "unknown_media_type")
        elif g is None:
            singles.append((ident, rec))
        elif not _valid_group(g) or _bad_id(str(g["id"])):
            gap_or_cull(ident, rec, "malformed_group")
        else:
            key = (str(PurePath(ident).parent), str(g["id"]))
            groups.setdefault(key, []).append((ident, rec))

    # 4. Stacks: (leader, record, group, alternates, notes, scene).
    stacks: list[tuple[str, dict[str, Any], Any, list[str], list[str], Any]] = [
        (i, r, None, [], [], _text(r.get("_scene"))) for i, r in singles
    ]
    for (_, gid), members in sorted(groups.items()):
        primaries = [m for m in members if m[1]["group"]["primary"]]
        if len(primaries) != 1:
            reason = "group_primary_missing" if not primaries else "group_ambiguous"
            for ident, rec in members:
                gap_or_cull(ident, rec, reason)
            continue
        kept = sorted(m for m in members if m[1].get("user_rating") == "keep")
        pick = kept[0] if kept else primaries[0]
        kind = _kind(pick[1]["group"].get("kind"))
        group = {"kind": kind, "id": gid}
        # The indexer copies the primary's model rating onto every stub. When
        # the leader is that primary's model cull, stubs with the same copied
        # cull stay together as alternates instead of one card per frame.
        model_cull = ("model", "cull")
        stub_cull_leader = (
            _rating(pick[1])[:2] == model_cull
            and _rating(primaries[0][1])[:2] == model_cull
        )
        alts: list[str] = []
        inherited = 0
        for ident, rec in sorted(members):
            if ident == pick[0]:
                continue
            source, rating, _ = _rating(rec)
            copied_cull = (
                stub_cull_leader
                and not rec["group"]["primary"]
                and (source, rating) == model_cull
            )
            if rating == "cull" and not copied_cull:
                # Any other reject gets its own stack, so an editor cull stays
                # findable and no reject rides under a recommended leader.
                # A non-primary's assessment and scene came from the primary,
                # so the scene is dropped and the evidence says so.
                own = [f"rejected member of {kind} group, shown on its own"]
                scene = _text(rec.get("_scene"))
                if not rec["group"]["primary"]:
                    own.append(_copied_note(source))
                    scene = None
                stacks.append((ident, rec, group, [], own, scene))
            elif len(alts) < MAX_ALTERNATES:
                alts.append(ident)
                inherited += copied_cull
            else:
                gap(ident, "alternate_over_limit")
        notes = [f"{kind} group: {len(alts)} alternate(s) stacked"]
        if inherited:
            notes.append(
                f"{inherited} alternate(s) carry the model cull copied from the "
                "group primary, not assessed on their own"
            )
        if pick is not primaries[0]:
            notes.append(COPIED)
        scene = _text(pick[1].get("_scene"))
        stacks.append((pick[0], pick[1], group, alts, notes, scene))

    # 5. Rank every stack. Untimed records sort after timed ones by id only.
    ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for ident, rec, group, alts, extra, scene in stacks:
        source, rating, rnotes = _rating(rec)
        timed = recorded_month(rec) is not None
        ct = rec["creation_time"].strip() if timed else None
        evidence = [f"{source} rated {rating}" if rating else "unrated", *rnotes]
        evidence += extra + ([dup_notes[ident]] if ident in dup_notes else [])
        if not timed:
            evidence.append("creation time unknown, sorted last in its tier")
        item = {
            "id": ident,
            "media_type": "image",
            "rating": rating,
            "rating_source": source,
            "creation_time": ct,
            "scene": scene,
            "group": group,
            "alternates": alts,
            "evidence": evidence,
        }
        tier = CULL_TIERS.index((source, rating))
        ranked.append(((tier, not timed, ct or "", ident), item))
    ranked.sort(key=lambda p: p[0])
    photos = [item for _, item in ranked[:MAX_STACKS]]
    for _, item in ranked[MAX_STACKS:]:
        for ident in (item["id"], *item["alternates"]):
            gap(ident, "stack_over_limit")
    for rank, item in enumerate(photos, 1):
        item["rank"] = rank
    suggested = [p["id"] for p in photos if p["rating"] != "cull"][:n_photos]

    n_alts = sum(len(p["alternates"]) for p in photos)
    summary = {
        "baseline": "Deterministic metadata ranking. Editor keep, model keep, "
        "editor review, model review, unrated, then earlier rejects, then "
        "recorded time and id. It does not judge composition or learn taste.",
        "input_records": len(records),
        "stacks": len(photos),
        "alternates": n_alts,
        "rejected_stacks": sum(p["rating"] == "cull" for p in photos),
        "suggested": {"requested": n_photos, "returned": len(suggested)},
        "gaps_by_reason": dict(sorted(Counter(g["reason"] for g in gaps).items())),
    }
    return {
        "format": FORMAT,
        "version": VERSION,
        "input_records": len(photos) + n_alts + len(gaps),
        "suggested": suggested,
        "gaps": sorted(gaps, key=lambda g: (g["reason"], g["id"])),
        "sheet": {"photos": photos, "videos": [], "summary": summary, "omitted": []},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--photos", type=_nonneg, default=DEFAULT_PHOTOS)
    args = parser.parse_args(argv)
    try:
        data = load_strict_json(sys.stdin)
    except StrictJSONError as e:
        print(f"error: stdin rejected, {e}", file=sys.stderr)
        return 2
    if not isinstance(data, list):
        print("error: expected the JSON array from fdx-query --json", file=sys.stderr)
        return 2
    json.dump(build(data, args.photos), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
