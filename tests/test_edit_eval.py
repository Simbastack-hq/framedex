"""Tests for edit_eval. Synthetic, hermetic, no subprocess."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any

import pytest

from framedex import edit_eval
from framedex.edit_eval import EvalError, evaluate

EXAMPLE: dict[str, Any] = {
    "format": "framedex-edit-eval/1",
    "k": 5,
    "confident_at": 0.5,
    "labels": [
        {
            "query": "q01",
            "kind": "positive",
            "expected": [
                {"shot": "shot-a1", "start": 10, "end": 14},
                {"shot": "shot-b7"},
            ],
        },
        {
            "query": "q02",
            "kind": "positive",
            "expected": [{"shot": "shot-c2", "start": 3, "end": 5}],
        },
        {"query": "q03", "kind": "negative"},
        {"query": "q04", "kind": "negative"},
        {
            "query": "q05",
            "kind": "shortlist",
            "picks": ["shot-d1", "shot-e1"],
            "scenes": {"scene-d": ["shot-d1", "shot-d2"], "scene-e": ["shot-e1"]},
        },
    ],
    "results": [
        {
            "query": "q01",
            "ranked": [
                {"shot": "shot-x9", "confidence": 0.9},
                {"shot": "shot-a1", "start": 13, "end": 20, "confidence": 0.8},
                {"shot": "shot-a1", "start": 13, "end": 20, "confidence": 0.8},
            ],
        },
        {
            "query": "q02",
            "ranked": [{"shot": "shot-c2", "start": 5, "end": 8, "confidence": 0.7}],
        },
        {"query": "q03", "ranked": [], "abstain": True},
        {"query": "q04", "ranked": [{"shot": "shot-x1", "confidence": 0.6}]},
        {"query": "q05", "ranked": [{"shot": "shot-d2"}, {"shot": "shot-z3"}]},
    ],
}


def doc(**changes: Any) -> dict[str, Any]:
    out = copy.deepcopy(EXAMPLE)
    out.update(changes)
    return out


def test_example_report() -> None:
    r = evaluate(doc())
    assert r["positive"] == {
        "queries": 2,
        "asset_hits": 2,
        "moment_hits": 1,
        "abstained": 0,
        "asset_hit_rate": 1.0,
        "moment_hit_rate": 0.5,
    }
    assert r["negative"]["confident_false"] == 1
    assert r["negative"]["abstained"] == 1
    assert r["shortlist"]["exact_recall"] == 0.0
    assert r["shortlist"]["scene_recall"] == 0.5
    assert r["shortlist"]["returned"] == 2
    assert r["duplicates_ignored"] == 1


def test_touching_endpoints_do_not_overlap() -> None:
    row = next(q for q in evaluate(doc())["per_query"] if q["query"] == "q02")
    assert row["asset_hit"] and not row["moment_hit"]


def test_shot_only_alternative_counts_as_moment() -> None:
    d = doc()
    d["results"][0]["ranked"] = [{"shot": "shot-b7"}]
    assert evaluate(d)["per_query"][0]["moment_hit"] is True


def test_timed_label_needs_timed_result() -> None:
    d = doc()
    d["results"][0]["ranked"] = [{"shot": "shot-a1"}]
    row = evaluate(d)["per_query"][0]
    assert row["asset_hit"] and not row["moment_hit"]


def test_hit_outside_top_k_is_a_miss() -> None:
    d = doc(k=1)
    assert evaluate(d)["per_query"][0]["asset_hit"] is False


def test_duplicates_keep_their_rank_and_do_not_promote_later_hits() -> None:
    d = doc(k=2)
    d["results"][0]["ranked"] = [
        {"shot": "shot-x9"},
        {"shot": "shot-x9"},
        {"shot": "shot-a1", "start": 10, "end": 12},
    ]
    r = evaluate(d)
    row = r["per_query"][0]
    assert not row["asset_hit"] and not row["moment_hit"]
    assert r["duplicates_ignored"] == 1
    d["k"] = 3
    assert evaluate(d)["per_query"][0]["moment_hit"] is True


def test_confident_duplicate_on_negative_is_not_hidden() -> None:
    d = doc()
    d["results"][3]["ranked"] = [
        {"shot": "shot-x1", "confidence": 0.1},
        {"shot": "shot-x1", "confidence": 0.9},
    ]
    r = evaluate(d)
    assert r["negative"]["confident_false"] == 1
    assert r["duplicates_ignored"] == 2  # one here, one in the q01 example
    d["k"] = 1
    assert evaluate(d)["negative"]["confident_false"] == 0


def test_duplicates_do_not_double_count() -> None:
    d = doc()
    d["results"][4]["ranked"] = [{"shot": "shot-d1"}, {"shot": "shot-d1"}]
    s = evaluate(d)["shortlist"]
    assert (s["exact_found"], s["scenes_covered"], s["returned"]) == (1, 1, 1)


def test_low_confidence_negative_is_not_confident_false() -> None:
    d = doc()
    d["results"][3]["ranked"][0]["confidence"] = 0.2
    assert evaluate(d)["negative"]["confident_false"] == 0


def test_missing_confidence_counts_as_confident() -> None:
    d = doc()
    del d["results"][3]["ranked"][0]["confidence"]
    assert evaluate(d)["negative"]["confident_false"] == 1


def test_empty_kind_has_null_rate() -> None:
    d = doc()
    d["labels"] = d["labels"][:2]
    d["results"] = d["results"][:2]
    r = evaluate(d)
    assert r["negative"]["confident_false_rate"] is None
    assert r["shortlist"]["exact_recall"] is None


def test_abstained_positive_stays_in_denominator() -> None:
    d = doc()
    d["results"][1] = {"query": "q02", "ranked": [], "abstain": True}
    p = evaluate(d)["positive"]
    assert (p["queries"], p["asset_hits"], p["abstained"]) == (2, 1, 1)


SECRET = "IMG_PRIVATE_Holiday"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["results"].pop(),
        lambda d: d["results"].append({"query": SECRET, "ranked": []}),
        lambda d: d["results"].append(copy.deepcopy(d["results"][0])),
        lambda d: d["labels"].append(copy.deepcopy(d["labels"][0])),
        lambda d: d["labels"][0]["expected"].clear(),
        lambda d: d["labels"][0]["expected"][0].update(start=5, end=5),
        lambda d: d["labels"][0]["expected"][0].update(start=7, end=2),
        lambda d: d["labels"][0]["expected"][0].update(start=-1),
        lambda d: d["labels"][0]["expected"][0].update(start=True),
        lambda d: d["labels"][0]["expected"][0].pop("end"),
        lambda d: d["labels"][0]["expected"][0].update(shot=""),
        lambda d: d["labels"][0]["expected"][0].update(shot="/Volumes/x/a.mov"),
        lambda d: d["labels"][0]["expected"][0].update(shot=f"{SECRET} copy"),
        lambda d: d["labels"][4]["picks"].append("shot-q0"),
        lambda d: d["labels"][4]["picks"].append("shot-d1"),
        lambda d: d["labels"][4]["scenes"]["scene-e"].append("shot-d1"),
        lambda d: d["labels"][2].update(kind="maybe"),
        lambda d: d["results"][0].update(note=SECRET),
        lambda d: d["results"][2]["ranked"].append({"shot": "shot-x1"}),
        lambda d: d["results"][0]["ranked"][0].update(confidence=1.5),
        lambda d: d["results"][0].update(abstain="yes"),
        lambda d: d.update(k=0),
        lambda d: d.update(format="other"),
        lambda d: d.update(confident_at=0),
        lambda d: d["results"][0]["ranked"][0].update(confidence=10**400),
        lambda d: d["labels"][0]["expected"][0].update(end=10**400),
    ],
)
def test_bad_input_rejected_without_echo(mutate: Any) -> None:
    d = doc()
    mutate(d)
    with pytest.raises(EvalError) as err:
        evaluate(d)
    assert SECRET not in str(err.value) and "Volumes" not in str(err.value)


def run_cli(
    text: str, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> tuple[int, str, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    code = edit_eval.main([])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_example(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    code, out, err = run_cli(json.dumps(EXAMPLE), monkeypatch, capsys)
    assert code == 0 and not err
    assert json.loads(out) == evaluate(doc())


def test_cli_is_deterministic(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    d = doc()
    d["results"].reverse()
    first = run_cli(json.dumps(EXAMPLE), monkeypatch, capsys)[1]
    second = run_cli(json.dumps(d), monkeypatch, capsys)[1]
    assert first == second


@pytest.mark.parametrize(
    "text",
    [
        "not json " + SECRET,
        '{"format": NaN}',
        '{"format": "a", "format": "b"}',
        json.dumps(doc(results=[])),
    ],
)
def test_cli_bad_input(text: str, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    code, out, err = run_cli(text, monkeypatch, capsys)
    assert code == 2 and not out
    assert err.startswith("edit_eval: error:") and SECRET not in err


def _with(field: str) -> bytes:
    """The example with one raw JSON fragment spliced into results[0]."""
    text = json.dumps(EXAMPLE)
    return text.replace('"confidence": 0.9', field, 1).encode()


@pytest.mark.parametrize(
    "raw",
    [
        _with('"confidence": 1' + "0" * 5000),
        _with('"confidence": 0.' + "9" * 40),
        _with('"confidence": 1e999'),
        _with('"confidence": -Infinity'),
        _with(f'"confidence": 0.9, "confidence": 0.1, "x": "{SECRET}"'),
        _with('"confidence": 0.9, "note": "' + SECRET + '\\udc00"'),
        _with('"confidence": 0.9').replace(b"shot-x9", SECRET.encode() + b"\xff"),
        b"[" * 100 + b'"' + SECRET.encode() + b'"' + b"]" * 100,
        b"[" * 100000,
    ],
)
def test_cli_hostile_input_exits_2_without_echo(
    raw: bytes, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw)))
    code = edit_eval.main([])
    cap = capsys.readouterr()
    assert code == 2 and not cap.out
    assert cap.err.startswith("edit_eval: error:")
    assert SECRET not in cap.err and "\\x" not in cap.err


def test_cli_reads_valid_utf8_bytes(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    raw = json.dumps(EXAMPLE).encode()
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw)))
    assert edit_eval.main([]) == 0
    assert json.loads(capsys.readouterr().out) == evaluate(doc())


def test_documented_example_matches() -> None:
    text = (Path(__file__).parent.parent / "docs" / "evaluation.md").read_text()
    block = text.split("```json\n", 1)[1].split("```", 1)[0]
    assert json.loads(block) == EXAMPLE
