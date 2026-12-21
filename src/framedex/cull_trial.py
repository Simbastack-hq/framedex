"""
cull_trial.py — A blind, equal-budget trial of suggested frames against the
sharpest frames, scored later against withheld picks.

Two separate steps, both local and deterministic. Neither opens media, calls a
model or touches the network. `prepare` reads only stdin. `score` also opens the
frozen lists file named on the command line, and never opens a path found
inside input data. The format is documented in docs/cull-trial.md.

1. `prepare` reads pseudonymous records, measured sharpness and a budget. It
   freezes two lists of the same length from the same pool: the leaders
   `framedex.cull` would suggest from model evidence alone, and the sharpest
   frames. Editor ratings and other editorial fields are refused.
2. `score` reads the frozen lists and the withheld picks grouped by scene and
   reports exact hits and covered scenes for both lists.

Experimental and unreleased.

Usage:
    python -m framedex.cull_trial prepare < trial.json > lists.json
    python -m framedex.cull_trial score lists.json < picks.json
"""

from __future__ import annotations

import io
import json
import math
import re
import sys
from collections.abc import Set as AbstractSet
from decimal import Decimal, DecimalException
from typing import Any

from framedex import cull, edit_eval
from framedex.edit_eval import StrictJSONError, load_strict_json
from framedex.parsing import RATING_VALUES
from framedex.selects import recorded_month

INPUT_FORMAT = "framedex-cull-trial-input/1"
LISTS_FORMAT = "framedex-cull-trial-lists/1"
PICKS_FORMAT = "framedex-cull-trial-picks/1"
REPORT_FORMAT = "framedex-cull-trial-report/1"
# Opaque IDs only: no slash, backslash, colon, space or dot, so a path, a
# drive-relative name like C:x, a URL or a file name with an extension cannot
# pass. The grammar cannot prove an ID is anonymous.
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
RECORD_FIELDS = {"id", "model_rating", "creation_time", "group"}  # the allowlist
GROUP_FIELDS = {"id", "primary", "kind"}  # allowlist inside a record's group
# Fields that carry an editor's decision, an export or a sidecar location. They
# are refused by the allowlist anyway, these get a clearer message. `rating` is
# here because a copied effective rating cannot be told apart from a model one.
EDITORIAL_FIELDS = (
    "_sidecar_path",
    "effective_rating",
    "export",
    "path",
    "photos_uuid",
    "picked",
    "rating",
    "rating_source",
    "sidecar",
    "user_rating",
    "xmp",
)
ARMS = ("suggested", "sharpness")  # the two frozen lists, in report order


class TrialError(StrictJSONError):
    """Bad input. Messages name a field, a location or a count and never echo
    arbitrary input. Only the expected format and fixed field names appear."""


def _obj(
    value: Any,
    where: str,
    required: AbstractSet[str],
    optional: AbstractSet[str] = frozenset(),
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TrialError(f"{where} must be an object")
    editorial = sorted(k for k in EDITORIAL_FIELDS if k in value)
    if editorial:
        raise TrialError(
            f"{where} carries editorial field(s) {editorial}; withhold them"
        )
    missing = required - value.keys()
    if missing:
        raise TrialError(f"{where} is missing {sorted(missing)}")
    extra = value.keys() - required - optional
    if extra:
        raise TrialError(f"{where} has {len(extra)} field(s) outside the allowlist")
    return value


def _id(value: Any, where: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise TrialError(f"{where} must be an opaque ID (letters, digits, _ -)")
    return value


def _ids(value: Any, where: str, nonempty: bool = True) -> list[str]:
    if not isinstance(value, list) or (nonempty and not value):
        raise TrialError(f"{where} must be a {'nonempty ' if nonempty else ''}list")
    out = [_id(v, f"{where}[{i}]") for i, v in enumerate(value)]
    if len(set(out)) != len(out):
        raise TrialError(f"{where} repeats an ID")
    return out


def _budget(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TrialError(f"{where} must be a positive integer")
    return value


def _format(doc: dict[str, Any], expected: str, where: str) -> None:
    if doc["format"] != expected:
        raise TrialError(f"{where}.format must be {expected}")


def _record(raw: Any, where: str) -> dict[str, Any]:
    """One allowlisted record, translated to the row `cull.build` reads. The row
    never gets a `user_rating`, so no editor choice can reach the ranking."""
    r = _obj(raw, where, {"id"}, RECORD_FIELDS - {"id"})
    row: dict[str, Any] = {"path": _id(r["id"], f"{where}.id"), "media_type": "image"}
    if "model_rating" in r:
        if r["model_rating"] not in RATING_VALUES:
            raise TrialError(f"{where}.model_rating must be keep, review or cull")
        row["rating"] = r["model_rating"]
    if "creation_time" in r:
        if recorded_month(r) is None:
            raise TrialError(f"{where}.creation_time is not a recorded date and time")
        row["creation_time"] = r["creation_time"]
    if "group" in r:
        g = _obj(r["group"], f"{where}.group", {"id", "primary"}, {"kind"})
        if not isinstance(g["primary"], bool):
            raise TrialError(f"{where}.group.primary must be true or false")
        group = {"id": _id(g["id"], f"{where}.group.id"), "primary": g["primary"]}
        if "kind" in g:
            group["kind"] = _id(g["kind"], f"{where}.group.kind")
        row["group"] = group
    return row


Score = int | float | Decimal  # kept exact, never rounded through a float


def _score_value(value: Any, where: str) -> Score:
    """A finite score of zero or more, compared exactly as given. JSON
    integers stay int and fraction tokens stay Decimal (see `_load`)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise TrialError(f"{where} must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise TrialError(f"{where} must be finite")
    if isinstance(value, Decimal) and not value.is_finite():
        raise TrialError(f"{where} must be finite")
    if value < 0:
        raise TrialError(f"{where} must be zero or more")
    return value


def _sharpness(raw: Any, pool: set[str]) -> dict[str, Score]:
    if not isinstance(raw, dict):
        raise TrialError("input.sharpness must be an object of ID to score")
    missing, unknown = pool - raw.keys(), raw.keys() - pool
    if missing or unknown:
        raise TrialError(
            f"input.sharpness has {len(missing)} record(s) without a score and "
            f"{len(unknown)} ID(s) not in records"
        )
    return {i: _score_value(raw[i], "input.sharpness entry") for i in sorted(raw)}


def prepare(doc: Any) -> dict[str, Any]:
    """Freeze the suggested and sharpest lists at one budget. Pure. Raises
    TrialError on bad input, including any editorial field."""
    doc = _obj(doc, "input", {"format", "budget", "records", "sharpness"})
    _format(doc, INPUT_FORMAT, "input")
    budget = _budget(doc["budget"], "input.budget")
    raw = doc["records"]
    if not isinstance(raw, list) or not raw:
        raise TrialError("input.records must be a nonempty list")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    primaries: dict[str, int] = {}
    for i, rec in enumerate(raw):
        row = _record(rec, f"input.records[{i}]")
        if row["path"] in seen:
            raise TrialError(f"input.records[{i}].id repeats an earlier record")
        seen.add(row["path"])
        if "group" in row:
            gid = row["group"]["id"]
            primaries[gid] = primaries.get(gid, 0) + row["group"]["primary"]
        rows.append(row)
    bad_groups = sum(n != 1 for n in primaries.values())
    if bad_groups:
        raise TrialError(f"{bad_groups} group(s) do not have exactly one primary")
    if budget > len(rows):
        raise TrialError(f"input.budget is larger than the pool of {len(rows)}")
    scores = _sharpness(doc["sharpness"], seen)

    manifest = cull.build(rows, budget)
    if manifest["gaps"]:
        reasons = sorted({g["reason"] for g in manifest["gaps"]})
        raise TrialError(
            f"{len(manifest['gaps'])} record(s) cannot be reviewed: {reasons}"
        )
    suggested: list[str] = manifest["suggested"]
    if len(suggested) != budget:
        # Counts only. A group gives at most one leader, and model culls are
        # never suggested, so either can leave fewer leaders than the budget.
        raise TrialError(
            f"only {len(suggested)} leader(s) can be suggested, fewer than "
            f"input.budget of {budget}; each group gives at most one leader and "
            "model culls can leave fewer"
        )
    # Highest first, ties by ID: a stable reverse sort over ID-sorted keys. No
    # score is negated, since Decimal negation rounds to context precision.
    by_id = sorted(scores)
    sharpest = sorted(by_id, key=scores.__getitem__, reverse=True)[:budget]
    return {
        "format": LISTS_FORMAT,
        "budget": budget,
        "pool": sorted(seen),
        "suggested": suggested,
        "sharpness": sharpest,
    }


def _parse_lists(doc: Any) -> dict[str, Any]:
    doc = _obj(doc, "lists", {"format", "budget", "pool", *ARMS})
    _format(doc, LISTS_FORMAT, "lists")
    budget = _budget(doc["budget"], "lists.budget")
    pool = set(_ids(doc["pool"], "lists.pool"))
    for arm in ARMS:
        ids = _ids(doc[arm], f"lists.{arm}")
        if len(ids) != budget:
            raise TrialError(f"lists.{arm} has {len(ids)} frame(s), budget {budget}")
        if not pool.issuperset(ids):
            raise TrialError(f"lists.{arm} names frame(s) outside lists.pool")
    return {"budget": budget, "pool": pool} | {arm: doc[arm] for arm in ARMS}


def _parse_picks(doc: Any, pool: set[str]) -> dict[str, dict[str, list[str]]]:
    doc = _obj(doc, "picks", {"format", "scenes"})
    _format(doc, PICKS_FORMAT, "picks")
    scenes = doc["scenes"]
    if not isinstance(scenes, dict) or not scenes:
        raise TrialError("picks.scenes must be a nonempty object")
    placed: set[str] = set()
    out: dict[str, dict[str, list[str]]] = {}
    for s, (scene, raw) in enumerate(scenes.items()):
        where = f"picks.scenes[{s}]"
        _id(scene, f"{where} name")
        body = _obj(raw, where, {"frames", "picks"})
        frames = _ids(body["frames"], f"{where}.frames")
        picks = _ids(body["picks"], f"{where}.picks", nonempty=False)
        if placed.intersection(frames):
            raise TrialError(f"{where}.frames repeats a frame of an earlier scene")
        if not pool.issuperset(frames):
            raise TrialError(f"{where}.frames names frame(s) outside lists.pool")
        if not set(frames).issuperset(picks):
            raise TrialError(f"{where}.picks names frame(s) outside its scene")
        placed.update(frames)
        out[scene] = {"frames": frames, "picks": picks}
    if not any(body["picks"] for body in out.values()):
        raise TrialError("picks.scenes holds no pick")
    return out


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def score(lists_doc: Any, picks_doc: Any) -> dict[str, Any]:
    """Score frozen lists against withheld picks. Pure. Counting reuses the
    shortlist measures of `framedex.edit_eval`."""
    lists = _parse_lists(lists_doc)
    scenes = _parse_picks(picks_doc, lists["pool"])
    label = {
        "kind": "shortlist",
        "picks": [p for body in scenes.values() for p in body["picks"]],
        "scenes": {name: body["frames"] for name, body in scenes.items()},
    }
    run = {
        "format": edit_eval.FORMAT,
        "labels": [label | {"query": arm} for arm in ARMS],
        "results": [
            {"query": arm, "ranked": [{"shot": s} for s in lists[arm]]} for arm in ARMS
        ],
    }
    rows = {r["query"]: r for r in edit_eval.evaluate(run)["per_query"]}
    scene_of = {f: name for name, body in scenes.items() for f in body["frames"]}
    all_picks = set(label["picks"])
    want = {scene_of[p] for p in all_picks}
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "budget": lists["budget"],
        "pool": len(lists["pool"]),
        "reviewed_share": _rate(lists["budget"], len(lists["pool"])),
    }
    for arm in ARMS:
        row, shown = rows[arm], set(lists[arm])
        covered = {scene_of[f] for f in shown if f in scene_of} & want
        report[arm] = {
            "frames": row["returned"],
            "exact_hits": row["exact_found"],
            "picks": row["picks"],
            "exact_recall": _rate(row["exact_found"], row["picks"]),
            "scenes_covered": row["scenes_covered"],
            "scenes": row["scenes"],
            "scene_recall": _rate(row["scenes_covered"], row["scenes"]),
            "hits": sorted(all_picks & shown),
            "missed_picks": sorted(all_picks - shown),
            "missed_scenes": sorted(want - covered),
        }
    return report


def _load(stream: Any) -> Any:
    """Parse one JSON document under every limit of `load_strict_json`, then
    read the same text again keeping numbers exact: integers as int, fraction
    and exponent tokens as Decimal. The first pass has already refused what
    the second could disagree on (bad UTF-8, repeats, NaN, size, depth).
    A token whose exponent Decimal cannot hold exactly (e.g. `1e-<huge>`,
    which is a finite 0.0 as a float) is refused, never rounded."""
    raw = stream.buffer.read() if hasattr(stream, "buffer") else stream.read()
    load_strict_json(io.BytesIO(raw) if isinstance(raw, bytes) else io.StringIO(raw))
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    try:
        return json.loads(text, parse_float=Decimal)
    except DecimalException:
        raise StrictJSONError(
            "input has a number whose exponent is out of range"
        ) from None


def _load_path(path: str) -> Any:
    with open(path, "rb") as fh:
        return _load(fh)


def main(argv: list[str] | None = None) -> int:
    """Run one step. Exit 2 on bad input or usage, with nothing on stdout."""
    args = sys.argv[1:] if argv is None else argv
    usage = (
        "usage: python -m framedex.cull_trial prepare < trial.json\n"
        "       python -m framedex.cull_trial score lists.json < picks.json"
    )
    try:
        if args == ["prepare"]:
            out = prepare(_load(sys.stdin))
        elif len(args) == 2 and args[0] == "score":
            try:
                lists_doc = _load_path(args[1])
            except OSError:
                raise TrialError("the lists file cannot be read") from None
            out = score(lists_doc, _load(sys.stdin))
        else:
            print(usage, file=sys.stderr)
            return 2
    except StrictJSONError as exc:
        print(f"cull_trial: error: {exc}", file=sys.stderr)
        return 2
    json.dump(out, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
