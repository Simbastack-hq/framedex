"""Tests for framedex.cull_trial. Invented records only. The one repo file read
is docs/cull-trial.md, for its worked example."""

from __future__ import annotations

import copy
import decimal
import io
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from framedex import cull_trial as ct

DOC = Path(__file__).parents[1] / "docs" / "cull-trial.md"


def _doc_blocks() -> list[Any]:
    """The four JSON blocks of the worked example: input, lists, picks, report."""
    blocks = re.findall(r"```json\n(.*?)```", DOC.read_text(), re.S)
    assert len(blocks) == 4
    return [json.loads(b) for b in blocks]


def trial(**kw: Any) -> dict[str, Any]:
    doc: dict[str, Any] = copy.deepcopy(_doc_blocks()[0])
    doc.update(kw)
    return doc


def lists() -> dict[str, Any]:
    return copy.deepcopy(_doc_blocks()[1])


def picks() -> dict[str, Any]:
    return copy.deepcopy(_doc_blocks()[2])


def fails(match: str, fn: Any, *args: Any) -> str:
    with pytest.raises(ct.TrialError, match=match) as info:
        fn(*args)
    return str(info.value)


# --- worked example and CLI ---------------------------------------------------


def test_worked_example_in_docs_matches_both_steps() -> None:
    doc_input, doc_lists, doc_picks, doc_report = _doc_blocks()
    assert ct.prepare(doc_input) == doc_lists
    assert ct.score(doc_lists, doc_picks) == doc_report


def test_coverage_hit_is_not_an_exact_hit() -> None:
    report = ct.score(lists(), picks())
    s = report["suggested"]
    assert "f01" not in s["hits"] and "f02" in s["missed_picks"]
    assert "s1" not in s["missed_scenes"]


def run_cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stdin: str,
    *args: str,
) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode())))
    code = ct.main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_cli_runs_both_steps(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    doc_input, doc_lists, doc_picks, doc_report = _doc_blocks()
    code, out, _ = run_cli(monkeypatch, capsys, json.dumps(doc_input), "prepare")
    assert code == 0 and json.loads(out) == doc_lists
    frozen = tmp_path / "lists.json"
    frozen.write_text(out)
    code, out, _ = run_cli(
        monkeypatch, capsys, json.dumps(doc_picks), "score", str(frozen)
    )
    assert code == 0 and json.loads(out) == doc_report


@pytest.mark.parametrize(
    "args", [[], ["score"], ["prepare", "x"], ["bogus"], ["score", "a", "b"]]
)
def test_cli_usage_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> None:
    code, out, err = run_cli(monkeypatch, capsys, "{}", *args)
    assert code == 2 and out == "" and "usage" in err


def test_cli_bad_input_prints_nothing_and_no_value(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = trial()
    doc["records"][0]["id"] = "Secret/IMG_0001.CR3"
    code, out, err = run_cli(monkeypatch, capsys, json.dumps(doc), "prepare")
    assert code == 2 and out == ""
    assert "Secret" not in err and "IMG_0001" not in err


def test_cli_rejects_nan_score(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    text = json.dumps(trial()).replace('"f03": 90', '"f03": NaN')
    code, out, err = run_cli(monkeypatch, capsys, text, "prepare")
    assert code == 2 and out == "" and "NaN" in err


def test_cli_missing_lists_file(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    missing = str(tmp_path / "nope.json")
    code, out, err = run_cli(monkeypatch, capsys, "{}", "score", missing)
    assert code == 2 and out == "" and "cannot be read" in err
    assert "nope" not in err


# --- prepare: blinding and allowlist ------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "user_rating",
        "effective_rating",
        "rating",
        "rating_source",
        "picked",
        "export",
        "xmp",
        "sidecar",
        "_sidecar_path",
        "path",
        "photos_uuid",
    ],
)
def test_editorial_fields_are_refused(field: str) -> None:
    doc = trial()
    doc["records"][2][field] = "keep"
    fails(rf"editorial field\(s\) \['{field}'\]", ct.prepare, doc)


@pytest.mark.parametrize("field", ["rank", "keywords", "scene", "stars"])
def test_other_extra_fields_are_refused(field: str) -> None:
    doc = trial()
    doc["records"][0][field] = 5
    fails("outside the allowlist", ct.prepare, doc)


def test_extra_group_and_top_level_fields_are_refused() -> None:
    doc = trial()
    doc["records"][0]["group"]["members"] = ["f02"]
    fails(r"records\[0\]\.group has 1 field", ct.prepare, doc)
    fails("input has 1 field", ct.prepare, trial(picks=["f02"]))


def test_suggestions_ignore_record_order() -> None:
    doc = trial()
    expected = ct.prepare(doc)
    doc["records"].reverse()
    doc["sharpness"] = dict(reversed(list(doc["sharpness"].items())))
    assert ct.prepare(doc) == expected


def test_suggestions_use_model_evidence_not_sharpness() -> None:
    doc = trial()
    doc["sharpness"] = {k: 1000 - v for k, v in doc["sharpness"].items()}
    assert ct.prepare(doc)["suggested"] == lists()["suggested"]


def test_unrated_records_fill_the_budget_by_time_then_id() -> None:
    records = [
        {"id": "b", "creation_time": "2026-01-01T10:00:00"},
        {"id": "a"},
        {"id": "c", "creation_time": "2026-01-01T09:00:00"},
    ]
    doc = trial(records=records, sharpness={"a": 1, "b": 1, "c": 1}, budget=3)
    out = ct.prepare(doc)
    assert out["suggested"] == ["c", "b", "a"]
    assert out["sharpness"] == ["a", "b", "c"]  # equal scores tie by ID


def test_sharpness_baseline_is_deterministic_and_ignores_groups() -> None:
    out = ct.prepare(trial())
    assert out["sharpness"] == ["f04", "f02", "f01"]
    assert len(set(out["suggested"])) == len(out["sharpness"]) == out["budget"]


# --- prepare: invalid data ----------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    ["dir/f01", "f01.jpg", "IMG_0412.CR3", "has space", "", "-lead", "x" * 65, 7],
)
def test_record_ids_must_be_opaque(bad: Any) -> None:
    doc = trial()
    doc["records"][0]["id"] = bad
    fails(r"records\[0\]\.id must be an opaque ID", ct.prepare, doc)


def test_group_ids_must_be_opaque() -> None:
    doc = trial()
    doc["records"][0]["group"]["id"] = "shoot/g1"
    fails(r"group\.id must be an opaque ID", ct.prepare, doc)


PATH_LIKE = ["C:private", "c:", "file:x", "a:b", "C\\x", "https:x"]


@pytest.mark.parametrize("bad", PATH_LIKE)
@pytest.mark.parametrize("where", ["id", "group.id", "group.kind"])
def test_path_like_ids_refused_in_records(bad: str, where: str) -> None:
    doc = trial()
    rec = doc["records"][0]
    if where == "id":
        rec["id"] = bad
    else:
        rec["group"][where.split(".")[1]] = bad
    match = rf"records\[0\]\.{re.escape(where)} must be an opaque ID"
    msg = fails(match, ct.prepare, doc)
    assert ":" not in msg and "private" not in msg


@pytest.mark.parametrize("bad", PATH_LIKE)
@pytest.mark.parametrize("arm", ["pool", "suggested", "sharpness"])
def test_path_like_ids_refused_in_lists(bad: str, arm: str) -> None:
    d = lists()
    d[arm][0] = bad
    msg = fails(rf"lists\.{arm}\[0\] must be an opaque ID", ct.score, d, picks())
    assert "private" not in msg


@pytest.mark.parametrize("bad", PATH_LIKE)
def test_path_like_ids_refused_in_scenes(bad: str) -> None:
    p = picks()
    p["scenes"][bad] = p["scenes"].pop("s1")
    fails(r"scenes\[2\] name must be an opaque ID", ct.score, lists(), p)
    p = picks()
    p["scenes"]["s1"]["frames"][0] = bad
    fails(r"scenes\[0\]\.frames\[0\] must be an opaque ID", ct.score, lists(), p)
    p = picks()
    p["scenes"]["s1"]["picks"][0] = bad
    fails(r"scenes\[0\]\.picks\[0\] must be an opaque ID", ct.score, lists(), p)


def test_cli_drive_relative_id_fails_without_echo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = trial()
    doc["records"][0]["id"] = "C:private"
    code, out, err = run_cli(monkeypatch, capsys, json.dumps(doc), "prepare")
    assert code == 2 and out == ""
    assert "private" not in err and "C:" not in err


def test_duplicate_record_id() -> None:
    doc = trial()
    doc["records"].append({"id": "f03"})
    fails(r"records\[6\]\.id repeats", ct.prepare, doc)


def test_missing_and_unknown_scores() -> None:
    doc = trial()
    del doc["sharpness"]["f03"]
    fails("1 record\\(s\\) without a score and 0", ct.prepare, doc)
    doc = trial()
    doc["sharpness"]["zz"] = 5
    fails("0 record\\(s\\) without a score and 1", ct.prepare, doc)


@pytest.mark.parametrize("bad", [math.inf, math.nan, -1, True, "90", None])
def test_scores_must_be_finite_nonnegative_numbers(bad: Any) -> None:
    doc = trial()
    doc["sharpness"]["f03"] = bad
    fails("input.sharpness entry", ct.prepare, doc)


def _two_frames(a: str, b: str) -> str:
    """Trial JSON text with raw score tokens, so no float ever touches them."""
    return (
        '{"format": "framedex-cull-trial-input/1", "budget": 1,'
        ' "records": [{"id": "f01"}, {"id": "f02"}],'
        f' "sharpness": {{"f01": {a}, "f02": {b}}}}}'
    )


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("9007199254740992", "9007199254740993"),  # equal as floats
        ("2e-400", "3e-400"),  # both underflow to 0.0 as floats
        ("0.100000000000000000000000000001", "0.100000000000000000000000000002"),
        ("1", "1.0000000000000000000000001"),
        ("1.5", "15e-1000"),  # second is tiny, first must win
    ],
)
def test_cli_scores_compare_exactly(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    a: str,
    b: str,
) -> None:
    code, out, _ = run_cli(monkeypatch, capsys, _two_frames(a, b), "prepare")
    assert code == 0
    tiny_b = b.endswith("e-1000")
    assert json.loads(out)["sharpness"] == (["f01"] if tiny_b else ["f02"])
    # Swapping the scores swaps the winner, so the order is not an ID tie-break.
    code, out, _ = run_cli(monkeypatch, capsys, _two_frames(b, a), "prepare")
    assert code == 0
    assert json.loads(out)["sharpness"] == (["f02"] if tiny_b else ["f01"])


def test_big_integer_scores_compare_exactly_in_python() -> None:
    doc = json.loads(_two_frames("9007199254740992", "9007199254740993"))
    assert ct.prepare(doc)["sharpness"] == ["f02"]


def test_equal_scores_in_different_spellings_tie_by_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run_cli(monkeypatch, capsys, _two_frames("10.0", "1e1"), "prepare")
    assert code == 0 and json.loads(out)["sharpness"] == ["f01"]
    code, out, _ = run_cli(monkeypatch, capsys, _two_frames("0", "-0.0"), "prepare")
    assert code == 0 and json.loads(out)["sharpness"] == ["f01"]


@pytest.mark.parametrize(
    ("token", "message"),
    [
        ("-1e-400", "zero or more"),  # was negative zero through a float
        ("-0.0000000000000000000000000001", "zero or more"),
        ("1e400", "too large"),  # range limit kept
        ("1" * 33, "too large"),  # length limit kept for integers
        ("0." + "1" * 31, "too large"),  # and for fractions
    ],
)
def test_cli_score_tokens_keep_limits(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str,
    message: str,
) -> None:
    code, out, err = run_cli(monkeypatch, capsys, _two_frames("1", token), "prepare")
    assert code == 2 and out == "" and message in err
    assert token not in err


@pytest.mark.parametrize(
    "token",
    [
        "1e-9999999999999999999999",  # 0.0 as a float, no exact Decimal
        "0e9999999999999999999999",
        f"1e{decimal.MIN_ETINY - 1}",  # just past the exact range
        f"0e{decimal.MAX_EMAX + 1}",
    ],
)
def test_cli_score_exponent_out_of_range_fails_without_echo(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str,
) -> None:
    code, out, err = run_cli(monkeypatch, capsys, _two_frames("1", token), "prepare")
    assert code == 2 and out == ""
    assert "exponent is out of range" in err and "Traceback" not in err
    assert token not in err and token.split("e")[1] not in err


@pytest.mark.parametrize(
    ("token", "winner"),
    [
        (f"1e{decimal.MIN_ETINY}", "f02"),  # tiniest exact positive, beats 0
        (f"1e{decimal.MIN_EMIN}", "f02"),
        (f"0e{decimal.MAX_EMAX}", "f01"),  # a zero, ties 0 and loses on ID
    ],
)
def test_cli_score_exponent_bounds_accepted(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str,
    winner: str,
) -> None:
    code, out, _ = run_cli(monkeypatch, capsys, _two_frames("0", token), "prepare")
    assert code == 0
    assert json.loads(out)["sharpness"] == [winner]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (_two_frames("1", "2").replace('"f02": 2', '"f01": 2'), "repeated object key"),
        ("[" * 70 + "]" * 70, "nested too deeply"),
        ('{"a": "\\ud800"}', "invalid Unicode"),
    ],
)
def test_cli_strict_loader_limits_still_apply(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
    message: str,
) -> None:
    code, out, err = run_cli(monkeypatch, capsys, text, "prepare")
    assert code == 2 and out == "" and message in err


def test_cli_rejects_invalid_utf8(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _two_frames("1", "2").encode().replace(b"f01", b"f\xff1", 1)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    assert ct.main(["prepare"]) == 2
    out, err = capsys.readouterr()
    assert out == "" and "not valid UTF-8" in err


def test_frozen_lists_file_uses_the_same_strict_loader(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    frozen = tmp_path / "lists.json"
    frozen.write_text('{"budget": 1, "budget": 2}')
    code, out, err = run_cli(
        monkeypatch, capsys, json.dumps(picks()), "score", str(frozen)
    )
    assert code == 2 and out == "" and "repeated object key" in err


@pytest.mark.parametrize("bad", [0, -2, True, 2.0, "3", None])
def test_budget_must_be_positive_integer(bad: Any) -> None:
    fails("input.budget must be a positive integer", ct.prepare, trial(budget=bad))


def test_budget_larger_than_pool() -> None:
    fails("larger than the pool of 6", ct.prepare, trial(budget=7))


def test_budget_the_model_cannot_fill() -> None:
    # Four stacks are not culled: the f01+f02 burst, f03, f05, f06. f04 is.
    assert len(ct.prepare(trial(budget=4))["suggested"]) == 4
    msg = fails(
        "only 4 leader\\(s\\) can be suggested, fewer than input.budget of 5",
        ct.prepare,
        trial(budget=5),
    )
    assert "at most one leader" in msg and "model culls can leave fewer" in msg


def test_grouped_only_shortfall_without_ratings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # One primary + two alternates, no model ratings: grouping alone gives one
    # leader, so budget 2 cannot be filled though no frame is a model cull.
    records = _big_group(2)
    assert len(records) == 3 and not any("model_rating" in r for r in records)
    sharp = {r["id"]: 1 for r in records}
    doc = trial(records=records, sharpness=sharp, budget=2)
    msg = fails("only 1 leader\\(s\\) can be suggested", ct.prepare, doc)
    assert "of 2" in msg and "at most one leader" in msg
    code, out, err = run_cli(monkeypatch, capsys, json.dumps(doc), "prepare")
    assert code == 2 and out == ""
    # The whole stderr is fixed text plus counts: no record or group name.
    assert err == (
        "cull_trial: error: only 1 leader(s) can be suggested, fewer than "
        "input.budget of 2; each group gives at most one leader and model "
        "culls can leave fewer\n"
    )
    assert "a000" not in err and "a001" not in err


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("model_rating", "great", "model_rating must be keep"),
        ("model_rating", None, "model_rating must be keep"),
        ("creation_time", "2026-02-30", "creation_time is not"),
        ("creation_time", 20260101, "creation_time is not"),
        ("group", {"id": "g9"}, "missing \\['primary'\\]"),
        ("group", {"id": "g9", "primary": "yes"}, "primary must be true"),
        ("group", [], "group must be an object"),
    ],
)
def test_invalid_record_values(field: str, value: Any, match: str) -> None:
    doc = trial()
    doc["records"][3][field] = value
    fails(match, ct.prepare, doc)


def test_group_needs_exactly_one_primary() -> None:
    doc = trial()
    doc["records"][1]["group"]["primary"] = True
    fails("1 group\\(s\\) do not have exactly one primary", ct.prepare, doc)
    doc = trial()
    doc["records"][0]["group"]["primary"] = False
    fails("1 group\\(s\\)", ct.prepare, doc)


def _big_group(alternates: int) -> list[dict[str, Any]]:
    return [{"id": "p", "group": {"id": "g", "primary": True}}] + [
        {"id": f"a{i:03d}", "group": {"id": "g", "primary": False}}
        for i in range(alternates)
    ]


def test_group_of_201_frames_fits() -> None:
    records = _big_group(200)  # one primary + 200 alternates = 201 frames
    assert len(records) == 201
    sharp = {r["id"]: 1.0 for r in records}
    out = ct.prepare(trial(records=records, sharpness=sharp, budget=1))
    assert out["suggested"] == ["p"]
    assert len(out["pool"]) == 201


def test_record_cull_would_drop_fails_instead() -> None:
    records = _big_group(201)  # one primary + 201 alternates = 202 frames
    assert len(records) == 202
    sharp = {r["id"]: 1.0 for r in records}
    doc = trial(records=records, sharpness=sharp, budget=1)
    fails(
        "1 record\\(s\\) cannot be reviewed: \\['alternate_over_limit'\\]",
        ct.prepare,
        doc,
    )


def test_group_limit_counts_stacked_alternates_not_members() -> None:
    # One primary + 200 alternates + one member with its own model cull = 202
    # frames. The reject is shown as its own stack, so nothing drops.
    records = _big_group(200)
    records[0]["model_rating"] = "keep"
    records.append(
        {"id": "r", "model_rating": "cull", "group": {"id": "g", "primary": False}}
    )
    assert len(records) == 202
    sharp = {r["id"]: 1 for r in records}
    out = ct.prepare(trial(records=records, sharpness=sharp, budget=1))
    assert out["suggested"] == ["p"]
    assert len(out["pool"]) == 202


@pytest.mark.parametrize(
    ("doc", "match"),
    [
        ([], "input must be an object"),
        ({"format": "x", "budget": 1, "records": [], "sharpness": {}}, "format"),
    ],
)
def test_bad_envelopes(doc: Any, match: str) -> None:
    fails(match, ct.prepare, doc)


def test_empty_records() -> None:
    fails("records must be a nonempty list", ct.prepare, trial(records=[]))


# --- score --------------------------------------------------------------------


def test_report_denominators_ignore_scenes_without_picks() -> None:
    p = picks()
    p["scenes"]["s3"]["picks"] = []
    report = ct.score(lists(), p)
    assert report["sharpness"]["scenes"] == 2
    assert report["sharpness"]["scenes_covered"] == 2
    assert report["sharpness"]["missed_scenes"] == []
    assert report["suggested"]["picks"] == 2


def test_unassigned_frames_never_cover() -> None:
    p = picks()
    p["scenes"]["s3"]["frames"] = ["f05"]
    assert ct.score(lists(), p)["suggested"]["scenes_covered"] == 2


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.update(suggested=["f01", "f06"]), "2 frame\\(s\\), budget 3"),
        (lambda d: d.update(sharpness=["f04", "f04", "f01"]), "repeats an ID"),
        (lambda d: d.update(suggested=["f01", "f06", "f99"]), "outside lists.pool"),
        (lambda d: d.update(budget=0), "positive integer"),
        (lambda d: d.update(format="other"), "lists.format"),
        (lambda d: d.update(note="x"), "outside the allowlist"),
        (lambda d: d.pop("sharpness"), "missing \\['sharpness'\\]"),
        (lambda d: d.update(pool=["f01", "f01"]), "lists.pool repeats"),
        (lambda d: d.update(user_rating={}), "editorial field"),
    ],
)
def test_bad_frozen_lists(mutate: Any, match: str) -> None:
    d = lists()
    mutate(d)
    fails(match, ct.score, d, picks())


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda s: s["s1"].update(picks=["f03"]), "outside its scene"),
        (lambda s: s["s2"].update(frames=["f02", "f03"]), "earlier scene"),
        (lambda s: s["s3"].update(frames=["f05", "f77"]), "outside lists.pool"),
        (lambda s: s["s1"].update(picks=["f02", "f02"]), "repeats an ID"),
        (lambda s: s["s1"].update(frames=[]), "nonempty list"),
        (lambda s: s["s1"].update(rank=1), "outside the allowlist"),
        (lambda s: s.update({"bad/scene": s.pop("s1")}), "opaque ID"),
        (lambda s: [b.update(picks=[]) for b in s.values()], "holds no pick"),
    ],
)
def test_bad_picks(mutate: Any, match: str) -> None:
    p = picks()
    mutate(p["scenes"])
    msg = fails(match, ct.score, lists(), p)
    assert "bad/scene" not in msg


def test_picks_envelope() -> None:
    fails("picks.format", ct.score, lists(), {"format": "x", "scenes": {}})
    fails(
        "nonempty object", ct.score, lists(), {"format": ct.PICKS_FORMAT, "scenes": {}}
    )


def test_prepare_never_sees_picks() -> None:
    """Changing the withheld picks changes the report but never the lists."""
    before = ct.prepare(trial())
    p = picks()
    p["scenes"]["s1"]["picks"] = ["f01"]
    ct.score(before, p)
    assert ct.prepare(trial()) == before
    assert ct.score(before, p)["suggested"]["hits"] == ["f01", "f03"]
