"""
edit_eval.py — Score precomputed retrieval results against pseudonymous labels.

Local and deterministic. Reads one JSON document on stdin, prints a JSON
report on stdout. It never runs retrieval, opens media or calls a model.
The picker under test must produce its results without seeing the labels.
The format is documented in docs/evaluation.md.

Usage:
    python -m framedex.edit_eval < run.json
"""

from __future__ import annotations

import json
import math
import re
import sys
from typing import Any

FORMAT = "framedex-edit-eval/1"
DEFAULT_K = 5  # positive hits count only within the first k results
DEFAULT_CONFIDENT_AT = (
    0.5  # a negative-query result at or above this is a confident false match
)
ID_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}"
)  # pseudonymous IDs only, no paths or spaces

Interval = tuple[float, float] | None


MAX_NUMBER_CHARS = 32  # longer number literals are rejected, never parsed
MAX_DEPTH = 64  # deepest allowed nesting of lists and objects


class StrictJSONError(ValueError):
    """Input the strict loader refuses. Messages never repeat an input value."""


class EvalError(StrictJSONError):
    """Bad input. Messages name a location, never an input value."""


def _reject_constant(_: str) -> float:
    raise StrictJSONError("input uses NaN or Infinity")


def _parse_int(text: str) -> int:
    if len(text) > MAX_NUMBER_CHARS:
        raise StrictJSONError("input has a number that is too large")
    return int(text)


def _parse_float(text: str) -> float:
    value = float(text) if len(text) <= MAX_NUMBER_CHARS else math.inf
    if not math.isfinite(value):
        raise StrictJSONError("input has a number that is too large")
    return value


def _no_dup_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise StrictJSONError("input has a repeated object key")
        out[key] = value
    return out


def _check_tree(value: Any) -> None:
    """Depth and Unicode check without recursion."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, (dict, list)) and depth > MAX_DEPTH:
            raise StrictJSONError("input is nested too deeply")
        if isinstance(node, dict):
            stack.extend((k, depth) for k in node)
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            stack.extend((v, depth + 1) for v in node)
        elif isinstance(node, str):
            try:
                node.encode("utf-8")
            except UnicodeEncodeError:
                raise StrictJSONError("input has invalid Unicode") from None


def load_strict_json(stream: Any) -> Any:
    """Parse one JSON document from a text stream, strictly.

    Rejects invalid UTF-8, lone surrogates, repeated keys, NaN and Infinity,
    number literals longer than MAX_NUMBER_CHARS or outside the float range,
    and nesting deeper than MAX_DEPTH. Shared by both experimental CLIs."""
    raw = stream.buffer.read() if hasattr(stream, "buffer") else stream.read()
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        doc = json.loads(
            text,
            parse_constant=_reject_constant,
            parse_int=_parse_int,
            parse_float=_parse_float,
            object_pairs_hook=_no_dup_keys,
        )
    except UnicodeDecodeError:
        raise StrictJSONError("input is not valid UTF-8") from None
    except RecursionError:
        raise StrictJSONError("input is nested too deeply") from None
    except json.JSONDecodeError as exc:
        raise StrictJSONError(
            f"input is not valid JSON (line {exc.lineno}, column {exc.colno})"
        ) from None
    except ValueError as exc:  # int() digit limit on newer Pythons
        if isinstance(exc, StrictJSONError):
            raise
        raise StrictJSONError("input has a number that is too large") from None
    _check_tree(doc)
    return doc


def _obj(
    value: Any, where: str, required: set[str], optional: set[str]
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise EvalError(f"{where} must be an object")
    missing = required - value.keys()
    extra = value.keys() - required - optional
    if missing:
        raise EvalError(f"{where} is missing {sorted(missing)}")
    if extra:
        raise EvalError(f"{where} has {len(extra)} unknown field(s)")
    return value


def _list(value: Any, where: str, nonempty: bool = False) -> list[Any]:
    if not isinstance(value, list) or (nonempty and not value):
        raise EvalError(f"{where} must be a {'nonempty ' if nonempty else ''}list")
    return value


def _id(value: Any, where: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise EvalError(f"{where} must be a pseudonymous ID (letters, digits, _ . : -)")
    return value


def _num(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvalError(f"{where} must be a number")
    try:
        number = float(value)
    except OverflowError:
        raise EvalError(f"{where} is too large") from None
    if not math.isfinite(number):
        raise EvalError(f"{where} must be finite")
    return number


def _interval(item: dict[str, Any], where: str) -> Interval:
    has_start, has_end = "start" in item, "end" in item
    if has_start != has_end:
        raise EvalError(f"{where} needs both start and end or neither")
    if not has_start:
        return None
    start, end = (
        _num(item["start"], f"{where}.start"),
        _num(item["end"], f"{where}.end"),
    )
    if start < 0 or start >= end:
        raise EvalError(f"{where} needs 0 <= start < end")
    return (start, end)


def _overlaps(a: Interval, b: Interval) -> bool:
    """Half-open [start, end) overlap. Touching endpoints do not overlap."""
    if a is None or b is None:
        return False
    return a[0] < b[1] and b[0] < a[1]


def _parse_labels(raw: Any) -> dict[str, dict[str, Any]]:
    queries: dict[str, dict[str, Any]] = {}
    for i, q in enumerate(_list(raw, "labels", nonempty=True)):
        where = f"labels[{i}]"
        kind = q.get("kind") if isinstance(q, dict) else None
        if kind == "positive":
            q = _obj(q, where, {"query", "kind", "expected"}, set())
            alts = []
            for j, e in enumerate(
                _list(q["expected"], f"{where}.expected", nonempty=True)
            ):
                w = f"{where}.expected[{j}]"
                e = _obj(e, w, {"shot"}, {"start", "end"})
                alts.append((_id(e["shot"], f"{w}.shot"), _interval(e, w)))
            label: dict[str, Any] = {"kind": kind, "expected": alts}
        elif kind == "negative":
            q = _obj(q, where, {"query", "kind"}, set())
            label = {"kind": kind}
        elif kind == "shortlist":
            q = _obj(q, where, {"query", "kind", "picks", "scenes"}, set())
            scene_of: dict[str, str] = {}
            scenes = q["scenes"]
            if not isinstance(scenes, dict) or not scenes:
                raise EvalError(f"{where}.scenes must be a nonempty object")
            for s_index, (scene, shots) in enumerate(scenes.items()):
                w = f"{where}.scenes[{s_index}]"
                _id(scene, w)
                for j, shot in enumerate(_list(shots, w, nonempty=True)):
                    if _id(shot, f"{w}[{j}]") in scene_of:
                        raise EvalError(f"{w}[{j}] is already in a scene")
                    scene_of[shot] = scene
            picks = set()
            for j, p in enumerate(_list(q["picks"], f"{where}.picks", nonempty=True)):
                if _id(p, f"{where}.picks[{j}]") not in scene_of or p in picks:
                    raise EvalError(f"{where}.picks[{j}] is repeated or in no scene")
                picks.add(p)
            label = {"kind": kind, "picks": picks, "scene_of": scene_of}
        else:
            raise EvalError(f"{where}.kind must be positive, negative or shortlist")
        qid = _id(q["query"], f"{where}.query")
        if qid in queries:
            raise EvalError(f"{where}.query repeats an earlier query")
        queries[qid] = label
    return queries


def _parse_results(
    raw: Any, labels: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for i, r in enumerate(_list(raw, "results")):
        where = f"results[{i}]"
        r = _obj(r, where, {"query", "ranked"}, {"abstain"})
        qid = _id(r["query"], f"{where}.query")
        if qid in results:
            raise EvalError(f"{where}.query repeats an earlier result")
        abstain = r.get("abstain", False)
        if not isinstance(abstain, bool):
            raise EvalError(f"{where}.abstain must be true or false")
        ranked = []
        for j, item in enumerate(_list(r["ranked"], f"{where}.ranked")):
            w = f"{where}.ranked[{j}]"
            item = _obj(item, w, {"shot"}, {"start", "end", "confidence"})
            conf = None
            if "confidence" in item:
                conf = _num(item["confidence"], f"{w}.confidence")
                if not 0 <= conf <= 1:
                    raise EvalError(f"{w}.confidence must be between 0 and 1")
            ranked.append((_id(item["shot"], f"{w}.shot"), _interval(item, w), conf))
        if abstain and ranked:
            raise EvalError(f"{where} abstains but also returns results")
        results[qid] = {"abstain": abstain or not ranked, "ranked": ranked}
    missing = labels.keys() - results.keys()
    unknown = results.keys() - labels.keys()
    if missing or unknown:
        raise EvalError(
            f"incomplete submission with {len(missing)} missing and {len(unknown)} unknown query ID(s)"
        )
    return results


def _count_duplicates(ranked: list[tuple[str, Interval, float | None]]) -> int:
    """Repeats of an earlier (shot, span). They are counted, not removed, so
    every result keeps its submitted rank."""
    return len(ranked) - len({(shot, interval) for shot, interval, _ in ranked})


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def evaluate(doc: Any) -> dict[str, Any]:
    """Score one parsed input document. Raises EvalError on bad input."""
    doc = _obj(doc, "input", {"format", "labels", "results"}, {"k", "confident_at"})
    if doc["format"] != FORMAT:
        raise EvalError(f"input.format must be {FORMAT}")
    k = doc.get("k", DEFAULT_K)
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise EvalError("input.k must be a positive integer")
    confident_at = _num(
        doc.get("confident_at", DEFAULT_CONFIDENT_AT), "input.confident_at"
    )
    if not 0 < confident_at <= 1:
        raise EvalError("input.confident_at must be above 0 and at most 1")
    labels = _parse_labels(doc["labels"])
    results = _parse_results(doc["results"], labels)

    pos = {"queries": 0, "asset_hits": 0, "moment_hits": 0, "abstained": 0}
    neg = {"queries": 0, "confident_false": 0, "abstained": 0}
    short = {
        "queries": 0,
        "picks": 0,
        "exact_found": 0,
        "scenes": 0,
        "scenes_covered": 0,
        "returned": 0,
    }
    per_query = []
    duplicates = 0
    for qid in sorted(labels):
        label, result = labels[qid], results[qid]
        # Score on submitted ranks. Removing repeats first would pull later
        # hits into the top k and could drop a confident copy on a negative.
        ranked = result["ranked"]
        duplicates += _count_duplicates(ranked)
        row: dict[str, Any] = {
            "query": qid,
            "kind": label["kind"],
            "abstained": result["abstain"],
        }
        if label["kind"] == "positive":
            top = ranked[:k]
            asset = any(s == e for s, _, _ in top for e, _ in label["expected"])
            moment = any(
                s == e and (ei is None or _overlaps(ri, ei))
                for s, ri, _ in top
                for e, ei in label["expected"]
            )
            row |= {"asset_hit": asset, "moment_hit": moment}
            pos["queries"] += 1
            pos["asset_hits"] += asset
            pos["moment_hits"] += moment
            pos["abstained"] += result["abstain"]
        elif label["kind"] == "negative":
            confident = any(c is None or c >= confident_at for _, _, c in ranked[:k])
            row["confident_false"] = confident
            neg["queries"] += 1
            neg["confident_false"] += confident
            neg["abstained"] += result["abstain"]
        else:
            returned = {s for s, _, _ in ranked}
            scene_of = label["scene_of"]
            want_scenes = {scene_of[p] for p in label["picks"]}
            got_scenes = {scene_of[s] for s in returned if s in scene_of} & want_scenes
            found = len(label["picks"] & returned)
            row |= {
                "exact_found": found,
                "picks": len(label["picks"]),
                "scenes_covered": len(got_scenes),
                "scenes": len(want_scenes),
                "returned": len(returned),
            }
            short["queries"] += 1
            short["picks"] += len(label["picks"])
            short["exact_found"] += found
            short["scenes"] += len(want_scenes)
            short["scenes_covered"] += len(got_scenes)
            short["returned"] += len(returned)
        per_query.append(row)

    return {
        "format": FORMAT,
        "k": k,
        "confident_at": confident_at,
        "positive": pos
        | {
            "asset_hit_rate": _rate(pos["asset_hits"], pos["queries"]),
            "moment_hit_rate": _rate(pos["moment_hits"], pos["queries"]),
        },
        "negative": neg
        | {"confident_false_rate": _rate(neg["confident_false"], neg["queries"])},
        "shortlist": short
        | {
            "exact_recall": _rate(short["exact_found"], short["picks"]),
            "scene_recall": _rate(short["scenes_covered"], short["scenes"]),
        },
        "duplicates_ignored": duplicates,
        "per_query": per_query,
    }


def main(argv: list[str] | None = None) -> int:
    """Read the run document on stdin and print the report. Exit 2 on bad input."""
    if argv:
        print("usage: python -m framedex.edit_eval < run.json", file=sys.stderr)
        return 2
    try:
        report = evaluate(load_strict_json(sys.stdin))
    except StrictJSONError as exc:
        print(f"edit_eval: error: {exc}", file=sys.stderr)
        return 2
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
