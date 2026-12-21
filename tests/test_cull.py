"""Tests for the fdx-cull review manifest. Hermetic: pure data, no media."""

from __future__ import annotations

import io
import json
import re
import sys
from typing import Any

import pytest

from framedex import cull
from framedex.selects import select

Rec = dict[str, Any]

ITEM_KEYS = {
    "id",
    "media_type",
    "rating",
    "rating_source",
    "creation_time",
    "scene",
    "group",
    "alternates",
    "evidence",
    "rank",
}


def rec(
    path: str,
    rating: str | None = None,
    user: str | None = None,
    ct: str | None = "2024-08-14T10:00:00",
    **kw: Any,
) -> Rec:
    r: Rec = {"path": path, "media_type": "image", "creation_time": ct, **kw}
    if rating is not None:
        r["rating"] = rating
    if user is not None:
        r["user_rating"] = user
    return r


def grp(gid: Any, primary: Any, kind: str = "burst", **kw: Any) -> Rec:
    return {"kind": kind, "id": gid, "primary": primary, **kw}


COPIED = "editor kept this non-primary frame, its assessment is copied"
JS_SPACE = "\t\n\v\f\r \xa0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    chr(c) for c in range(0x2000, 0x200B)
)
EMOJI = "\U0001f981"  # one code point, two UTF-16 units


def js_len(s: str) -> int:
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def js_id(s: Any) -> bool:
    """The contact sheet's id check: a string, at most 4096 units, not blank."""
    return isinstance(s, str) and js_len(s) <= 4096 and bool(s.strip(JS_SPACE))


def check_browser_limits(out: Rec) -> None:
    """Every per-field limit the contact sheet applies to an fdx-cull file."""
    for p in out["sheet"]["photos"]:
        assert js_id(p["id"]) and all(js_id(a) for a in p["alternates"])
        assert len(p["alternates"]) <= 200 and len(p["evidence"]) <= 64
        assert all(js_len(e) <= 8000 for e in p["evidence"])
        for field in ("scene", "creation_time"):
            assert p[field] is None or js_len(p[field]) <= 8000
        if p["group"] is not None:
            assert js_id(p["group"]["id"]) and js_len(p["group"]["kind"]) <= 200
    for g in out["gaps"]:
        assert js_id(g["id"]) and re.fullmatch(r"[a-z_]{1,40}", g["reason"])


def check_contract(out: Rec, records: list[Any]) -> None:
    check_browser_limits(out)
    assert list(out) == [
        "format",
        "version",
        "input_records",
        "suggested",
        "gaps",
        "sheet",
    ]
    assert (out["format"], out["version"]) == ("fdx-cull", 1)
    sheet = out["sheet"]
    assert list(sheet) == ["photos", "videos", "summary", "omitted"]
    assert sheet["videos"] == [] and sheet["omitted"] == []
    photos = sheet["photos"]
    n_alts = sum(len(p["alternates"]) for p in photos)
    assert (
        out["input_records"] == len(records) == len(photos) + n_alts + len(out["gaps"])
    )
    placed = [p["id"] for p in photos] + [a for p in photos for a in p["alternates"]]
    assert len(placed) == len(set(placed))
    leaders = {p["id"]: p for p in photos}
    assert len(out["suggested"]) == len(set(out["suggested"]))
    assert all(leaders[s]["rating"] != "cull" for s in out["suggested"])
    ranks = [leaders[s]["rank"] for s in out["suggested"]]
    assert ranks == sorted(ranks)
    for rank, p in enumerate(photos, 1):
        assert set(p) == ITEM_KEYS and p["rank"] == rank
        assert p["media_type"] == "image"
        assert p["rating_source"] in ("editor", "model", "none")
        assert p["rating"] in ("keep", "review", "cull", None)
        assert p["group"] is None or set(p["group"]) == {"kind", "id"}
        assert all(isinstance(a, str) for a in p["alternates"])
        assert all(isinstance(e, str) for e in p["evidence"])
    for g in out["gaps"]:
        assert set(g) == {"id", "reason"} and isinstance(g["id"], str)
    json.dumps(out, allow_nan=False)


def test_exact_envelope_for_small_shoot() -> None:
    records = [
        rec("/s/a.jpg", "keep", _scene="dawn"),
        rec("/s/b.jpg", "review", ct=None),
        rec("/s/c.jpg", "cull"),
    ]
    out = cull.build(records, 5)
    check_contract(out, records)
    assert out["suggested"] == ["/s/a.jpg", "/s/b.jpg"]
    assert out["gaps"] == []
    a, b, c = out["sheet"]["photos"]
    assert a == {
        "id": "/s/a.jpg",
        "media_type": "image",
        "rating": "keep",
        "rating_source": "model",
        "creation_time": "2024-08-14T10:00:00",
        "scene": "dawn",
        "group": None,
        "alternates": [],
        "evidence": ["model rated keep"],
        "rank": 1,
    }
    assert b["creation_time"] is None and c["rating"] == "cull"


def test_eight_thousand_photos_any_order() -> None:
    records = [
        rec(f"/shoot/{i:05d}.jpg", ("keep", "review", "cull")[i % 3])
        for i in range(8000)
    ]
    out = cull.build(records, 100)
    check_contract(out, records)
    assert len(out["sheet"]["photos"]) == 8000 and len(out["suggested"]) == 100
    flipped = cull.build(list(reversed(records)), 100)
    assert flipped == out


def test_suggestions_match_legacy_selects_order() -> None:
    records = [rec(f"/s/{i}.jpg", ("keep", "review", None)[i % 3]) for i in range(30)]
    records += [rec("/s/x.jpg", user="keep", ct="bad")]
    out = cull.build(records, 12)
    assert out["suggested"] == [p["id"] for p in select(records, n_photos=12)["photos"]]


def test_malformed_rows_and_unsupported_types_are_gaps() -> None:
    records = [
        "oops",
        {"media_type": "image"},
        rec("/" + "x" * 5000),
        rec("/s/clip.mov", media_type="video"),
        {"path": "/s/legacy.mov"},
        rec("/s/doc.pdf", media_type="pdf"),
        rec("/s/bad.jpg", "keep", group={"id": "g", "primary": "yes"}),
        rec("/s/ok.jpg", "keep", ct="2024-02-30", _scene="y" * 9000),
    ]
    out = cull.build(records)
    check_contract(out, records)
    assert out["gaps"] == [
        {"id": "#2", "reason": "id_too_long"},
        {"id": "/s/bad.jpg", "reason": "malformed_group"},
        {"id": "#0", "reason": "malformed_record"},
        {"id": "#1", "reason": "no_identifier"},
        {"id": "/s/clip.mov", "reason": "non_image"},
        {"id": "/s/legacy.mov", "reason": "non_image"},
        {"id": "/s/doc.pdf", "reason": "unknown_media_type"},
    ]
    (ok,) = out["sheet"]["photos"]
    assert ok["creation_time"] is None and ok["scene"] is None


def test_duplicates_keep_most_cautious_and_count_every_row() -> None:
    records = [
        rec("/s/a.jpg", "keep"),
        rec("/s/a.jpg", "keep", user="cull"),
        rec("/s/a.jpg", "review"),
        rec("/s/b.jpg", "keep"),
    ]
    out = cull.build(records)
    check_contract(out, records)
    assert out["suggested"] == ["/s/b.jpg"]
    assert out["gaps"] == [{"id": "/s/a.jpg", "reason": "duplicate"}] * 2
    culled = out["sheet"]["photos"][1]
    assert (culled["id"], culled["rating"], culled["rating_source"]) == (
        "/s/a.jpg",
        "cull",
        "editor",
    )


def test_interrupted_membership_on_a_repeated_row_taints_the_group() -> None:
    records = [
        rec("/s/1.jpg", "keep", group=grp("b", True)),
        rec("/s/2.jpg", "keep", group=grp("b", False)),
        rec("/s/2.jpg", "keep", group=grp("b", False, incomplete=True)),
        rec("/s/3.jpg", "keep", user="cull", group=grp("c", False)),
        rec("/s/3.jpg", "keep", group=grp("b", None)),
        rec("/s/4.jpg", "keep", group=grp("c", True)),
    ]
    out = cull.build(records)
    check_contract(out, records)
    assert out["sheet"]["photos"] == [] and out["suggested"] == []
    reasons = {(g["id"], g["reason"]) for g in out["gaps"]}
    assert ("/s/1.jpg", "group_incomplete") in reasons
    assert ("/s/3.jpg", "editor_cull") in reasons
    assert ("/s/4.jpg", "group_incomplete") in reasons


def test_rejected_members_never_ride_under_a_recommended_leader() -> None:
    records = [
        rec("/s/p.jpg", "keep", group=grp(7, True)),
        rec("/s/q.jpg", "keep", user="cull", group=grp(7, False)),
        # Defensive, inconsistent input. The indexer copies the primary's
        # model rating onto stubs, so a model cull stub under a model keep
        # primary only comes from older or hand-edited sidecars.
        rec("/s/r.jpg", "cull", group=grp(7, False)),
        rec("/s/s.jpg", "review", group=grp(7, False)),
    ]
    out = cull.build(records)
    check_contract(out, records)
    lead, q, r = out["sheet"]["photos"]
    assert lead["id"] == "/s/p.jpg" and lead["alternates"] == ["/s/s.jpg"]
    assert lead["group"] == {"kind": "burst", "id": "7"}
    assert (q["id"], q["rating"], q["alternates"]) == ("/s/q.jpg", "cull", [])
    assert (r["id"], r["rating_source"]) == ("/s/r.jpg", "model")
    assert out["suggested"] == ["/s/p.jpg"]


def indexed_burst(n: int, model: str, users: dict[int, str]) -> list[Rec]:
    """A burst as the indexer writes it. Frame 0 is the primary with the
    member list. Every stub copies the primary's model rating and points at
    it. `users` maps a frame number to an editor rating."""
    names = [f"{i:03d}.jpg" for i in range(n)]
    out = []
    for i, name in enumerate(names):
        g = grp("b1", i == 0, sharpness=120.5)
        if i == 0:
            g["members"] = names
        else:
            g["primary_file"] = names[0]
        out.append(
            rec(f"/b/{name}", model, users.get(i), _scene="Herd at dusk.", group=g)
        )
    return out


def test_model_cull_burst_stays_one_stack_with_editor_culls_apart() -> None:
    records = indexed_burst(100, "cull", {7: "cull", 40: "cull", 55: "review"})
    out = cull.build(records)
    check_contract(out, records)
    assert out["suggested"] == [] and out["gaps"] == []
    e7, e40, lead = out["sheet"]["photos"]
    assert (lead["id"], lead["rating"], lead["rating_source"]) == (
        "/b/000.jpg",
        "cull",
        "model",
    )
    assert len(lead["alternates"]) == 97
    assert "/b/055.jpg" in lead["alternates"]
    assert lead["scene"] == "Herd at dusk."
    assert lead["evidence"] == [
        "model rated cull",
        "burst group: 97 alternate(s) stacked",
        "96 alternate(s) carry the model cull copied from the group primary, "
        "not assessed on their own",
    ]
    # Explicit editor culls stay findable on their own, scene dropped.
    for p, ident in ((e7, "/b/007.jpg"), (e40, "/b/040.jpg")):
        assert (p["id"], p["rating_source"], p["alternates"]) == (ident, "editor", [])
        assert p["scene"] is None
    assert out["sheet"]["summary"]["rejected_stacks"] == 3


def test_editor_keep_in_a_model_cull_burst_splits_every_reject() -> None:
    records = indexed_burst(5, "cull", {3: "keep", 4: "cull"})
    out = cull.build(records, 5)
    check_contract(out, records)
    # The leader is recommended, so no reject rides under it. Nothing is
    # promoted beyond the editor's own keep.
    assert out["suggested"] == ["/b/003.jpg"]
    lead, *rest = out["sheet"]["photos"]
    assert (lead["id"], lead["alternates"]) == ("/b/003.jpg", [])
    assert COPIED in lead["evidence"]
    assert [(p["id"], p["rating_source"]) for p in rest] == [
        ("/b/004.jpg", "editor"),
        ("/b/000.jpg", "model"),
        ("/b/001.jpg", "model"),
        ("/b/002.jpg", "model"),
    ]
    assert all(p["alternates"] == [] and p["rating"] == "cull" for p in rest)


def test_editor_culled_primary_keeps_model_cull_stubs_apart() -> None:
    records = indexed_burst(3, "cull", {0: "cull"})
    out = cull.build(records)
    check_contract(out, records)
    assert [(p["id"], p["alternates"]) for p in out["sheet"]["photos"]] == [
        ("/b/000.jpg", []),
        ("/b/001.jpg", []),
        ("/b/002.jpg", []),
    ]


def test_model_cull_burst_respects_the_alternate_limit() -> None:
    records = indexed_burst(203, "cull", {})
    out = cull.build(records)
    check_contract(out, records)
    (lead,) = out["sheet"]["photos"]
    assert len(lead["alternates"]) == 200 and out["suggested"] == []
    assert out["gaps"] == [
        {"id": "/b/201.jpg", "reason": "alternate_over_limit"},
        {"id": "/b/202.jpg", "reason": "alternate_over_limit"},
    ]


def test_culled_primary_and_broken_groups_are_never_suggested() -> None:
    records = [
        rec("/a/p.jpg", "keep", user="cull", group=grp("g", True)),
        rec("/a/q.jpg", "keep", group=grp("g", False)),
        rec("/b/p.jpg", "keep", group=grp("g", True)),
        rec("/b/q.jpg", "keep", group=grp("g", True)),
        rec("/c/p.jpg", "keep", group=grp("g", False)),
        rec("/d/p.mov", "keep", media_type="video", group=grp("g", True)),
        rec("/d/q.jpg", "keep", group=grp("g", False)),
    ]
    out = cull.build(records)
    check_contract(out, records)
    assert out["suggested"] == []
    (stack,) = out["sheet"]["photos"]
    assert stack["id"] == "/a/p.jpg" and stack["rating"] == "cull"
    assert stack["alternates"] == ["/a/q.jpg"]
    by_id = {g["id"]: g["reason"] for g in out["gaps"]}
    assert by_id["/b/p.jpg"] == by_id["/b/q.jpg"] == "group_ambiguous"
    assert by_id["/c/p.jpg"] == by_id["/d/q.jpg"] == "group_primary_missing"


def test_editor_keep_leads_a_group() -> None:
    records = [
        rec("/s/p.jpg", "review", group=grp("g", True, kind="raw_jpeg")),
        rec("/s/k.jpg", "review", user="keep", group=grp("g", False, kind="raw_jpeg")),
    ]
    out = cull.build(records)
    check_contract(out, records)
    (stack,) = out["sheet"]["photos"]
    assert stack["id"] == "/s/k.jpg" and stack["alternates"] == ["/s/p.jpg"]
    assert stack["group"]["kind"] == "raw_jpeg"


def test_promoted_stub_carries_the_exact_selects_copied_marker() -> None:
    records = [
        rec("/s/p.jpg", "review", _scene="Lion at dawn.", group=grp("g", True)),
        rec(
            "/s/k.jpg",
            "review",
            user="keep",
            _scene="Lion at dawn.",
            group=grp("g", False),
        ),
    ]
    out = cull.build(records)
    check_contract(out, records)
    (stack,) = out["sheet"]["photos"]
    assert stack["id"] == "/s/k.jpg"
    assert COPIED in stack["evidence"] and cull.COPIED == COPIED
    (legacy,) = select(records)["photos"]
    assert COPIED in legacy["evidence"]
    # The leader's own copied scene stays, flagged by the marker above.
    assert stack["scene"] == "Lion at dawn."


def test_primary_leader_has_no_copied_marker() -> None:
    records = [
        rec("/s/p.jpg", "keep", group=grp("g", True)),
        rec("/s/q.jpg", "keep", group=grp("g", False)),
    ]
    (stack,) = cull.build(records)["sheet"]["photos"]
    assert not any("copied" in e for e in stack["evidence"])


def test_rejected_non_primary_never_claims_the_primary_assessment() -> None:
    records = [
        rec(
            "/s/p.jpg", "cull", user="cull", _scene="Primary text.", group=grp(1, True)
        ),
        rec("/s/k.jpg", "cull", user="keep", _scene="Copied.", group=grp(1, False)),
        rec("/s/m.jpg", "cull", _scene="Copied.", group=grp(1, False)),
        rec("/s/e.jpg", "keep", user="cull", _scene="Copied.", group=grp(1, False)),
    ]
    out = cull.build(records)
    check_contract(out, records)
    by_id = {p["id"]: p for p in out["sheet"]["photos"]}
    model, editor, primary = by_id["/s/m.jpg"], by_id["/s/e.jpg"], by_id["/s/p.jpg"]
    assert model["scene"] is None and editor["scene"] is None
    assert model["evidence"] == [
        "model rated cull",
        "rejected member of burst group, shown on its own",
        "non-primary frame, its model rating and assessment are copied from "
        "the group primary, not assessed on this frame, scene dropped",
    ]
    assert editor["evidence"][0] == "editor rated cull"
    assert editor["evidence"][2] == (
        "editor rejected this non-primary frame, its other assessment fields "
        "are copied from the group primary, scene dropped"
    )
    for p in (model, editor):
        assert COPIED not in p["evidence"]
    # The primary's own assessment is its own, so its scene stays.
    assert primary["scene"] == "Primary text."
    assert not any("copied" in e for e in primary["evidence"])
    assert COPIED in by_id["/s/k.jpg"]["evidence"]


@pytest.mark.parametrize("gid", [" ", "\t\n", "\ufeff", "\u3000", "x" * 4097])
def test_blank_or_overlong_group_id_is_a_malformed_group_gap(gid: str) -> None:
    records = [
        rec("/s/p.jpg", "keep", group=grp(gid, True)),
        rec("/s/q.jpg", "keep", user="cull", group=grp(gid, False)),
        rec("/s/ok.jpg", "keep"),
    ]
    out = cull.build(records)
    check_contract(out, records)
    assert out["gaps"] == [
        {"id": "/s/q.jpg", "reason": "editor_cull"},
        {"id": "/s/p.jpg", "reason": "malformed_group"},
    ]
    assert out["suggested"] == ["/s/ok.jpg"]


def test_long_or_blank_group_kind_keeps_evidence_short() -> None:
    long_kind = "k" * 7990
    records = [
        rec("/a/p.jpg", "keep", group=grp("g", True, kind=long_kind)),
        rec("/a/q.jpg", "cull", group=grp("g", False, kind=long_kind)),
        rec("/b/p.jpg", "keep", group=grp("g", True, kind="  ")),
        rec("/c/p.jpg", "keep", group=grp("g", True, kind=EMOJI * 100)),
        rec("/d/p.jpg", "keep", group=grp("g", True, kind=EMOJI * 101)),
    ]
    out = cull.build(records)
    check_contract(out, records)
    kinds = {p["id"]: p["group"]["kind"] for p in out["sheet"]["photos"]}
    assert kinds == {
        "/a/p.jpg": "unknown",
        "/a/q.jpg": "unknown",
        "/b/p.jpg": "unknown",
        "/c/p.jpg": EMOJI * 100,
        "/d/p.jpg": "unknown",
    }
    assert all(len(e) < 300 for p in out["sheet"]["photos"] for e in p["evidence"])


def test_lengths_count_utf16_units_like_the_browser() -> None:
    fits, over = "/" + EMOJI * 2047 + "a", "/" + EMOJI * 2048
    assert js_len(fits) == 4096 and js_len(over) == 4097 and len(over) < 4096
    records = [
        rec(fits, "keep", _scene=EMOJI * 4000),
        rec(over, "keep"),
        rec("/s/long-scene.jpg", "keep", _scene=EMOJI * 4001),
        rec("/s/g.jpg", "keep", group=grp(EMOJI * 2049, True)),
        rec("\ufeff\u2028"),
        rec("/s/lone.jpg", "keep", _scene="\ud800" * 8001),
    ]
    out = cull.build(records)
    check_contract(out, records)
    assert out["gaps"] == [
        {"id": "#1", "reason": "id_too_long"},
        {"id": "/s/g.jpg", "reason": "malformed_group"},
        {"id": "#4", "reason": "no_identifier"},
    ]
    scenes = {p["id"]: p["scene"] for p in out["sheet"]["photos"]}
    assert scenes == {
        fits: EMOJI * 4000,
        "/s/long-scene.jpg": None,
        "/s/lone.jpg": None,
    }


def test_alternate_and_stack_limits_become_gaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    burst = [rec("/b/000.jpg", "keep", group=grp("g", True))]
    burst += [rec(f"/b/{i:03d}.jpg", group=grp("g", False)) for i in range(1, 203)]
    out = cull.build(burst)
    check_contract(out, burst)
    assert len(out["sheet"]["photos"][0]["alternates"]) == 200
    assert [g["reason"] for g in out["gaps"]] == ["alternate_over_limit"] * 2

    monkeypatch.setattr(cull, "MAX_STACKS", 3)
    records = [rec(f"/s/{i}.jpg", "keep") for i in range(5)]
    out = cull.build(records, 10)
    check_contract(out, records)
    assert out["suggested"] == ["/s/0.jpg", "/s/1.jpg", "/s/2.jpg"]
    assert [g["id"] for g in out["gaps"]] == ["/s/3.jpg", "/s/4.jpg"]


def run_cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
    *argv: str,
) -> tuple[int, Any]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    code = cull.main(list(argv))
    return code, capsys.readouterr()


def test_cli_reads_stdin_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, cap = run_cli(
        monkeypatch, capsys, json.dumps([rec("/s/a.jpg", "keep")]), "--photos", "100"
    )
    assert code == 0 and json.loads(cap.out)["suggested"] == ["/s/a.jpg"]


@pytest.mark.parametrize(
    "text",
    [
        '[{"path": "/secret/a.jpg", "path": "/secret/b.jpg"}]',
        '{"path": "/secret/a.jpg"}',
        "[NaN]",
    ],
)
def test_cli_errors_do_not_leak_paths(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    code, cap = run_cli(monkeypatch, capsys, text)
    assert code == 2 and cap.out == "" and "secret" not in cap.err
