"""Tests for framedex.selects. Synthetic records only. The one file read is docs/selects.md."""

from __future__ import annotations

import io
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from framedex import selects


def rec(path: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "path": path,
        "media_type": "image",
        "rating": "keep",
        "creation_time": "2024-08-14T07:00:00",
        "keywords": ["Migration", "river"],
    }
    base.update(kw)
    return base


def ids(out: dict[str, Any], key: str = "photos") -> list[str]:
    return [i["id"] for i in out[key]]


def reasons(out: dict[str, Any]) -> dict[str, str]:
    return {o["id"]: o["reason"] for o in out["omitted"]}


def test_editor_choice_outranks_model_and_is_labelled() -> None:
    out = selects.select(
        [
            rec("/a/model_keep.jpg"),
            rec("/a/editor_review.jpg", rating="cull", user_rating="review"),
            rec("/a/editor_keep.jpg", rating="review", user_rating="keep"),
            rec("/a/model_review.jpg", rating="review"),
            rec("/a/unrated.jpg", rating="great"),
        ]
    )
    assert ids(out) == [
        "/a/editor_keep.jpg",
        "/a/model_keep.jpg",
        "/a/editor_review.jpg",
        "/a/model_review.jpg",
        "/a/unrated.jpg",
    ]
    first = out["photos"][0]
    assert (first["rating_source"], first["rank"]) == ("editor", 1)
    assert out["photos"][1]["rating_source"] == "model"
    assert out["photos"][4]["rating"] is None


def test_culls_never_surface() -> None:
    out = selects.select(
        [
            rec("/a/editor_cull.jpg", rating="keep", user_rating="cull"),
            rec("/a/model_cull.jpg", rating="cull"),
            rec("/a/bad_override.jpg", rating="cull", user_rating="maybe"),
        ]
    )
    assert out["photos"] == []
    assert reasons(out) == {
        "/a/editor_cull.jpg": "editor_cull",
        "/a/model_cull.jpg": "model_cull",
        "/a/bad_override.jpg": "model_cull",
    }


def test_month_uses_recorded_text_and_unknown_never_matches() -> None:
    out = selects.select(
        [
            rec("/a/aug.jpg", creation_time="2024-08-31T23:59:59Z"),
            rec("/a/sep.jpg", creation_time="2024-09-01T00:00:01+05:30"),
            rec("/a/none.jpg", creation_time=""),
            rec("/a/junk.jpg", creation_time=["2024-08"]),
            rec("/a/bad.jpg", creation_time="2024-13-01"),
            rec("/a/word.jpg", creation_time="2024-08-bad"),
            rec("/a/day32.jpg", creation_time="2024-08-32"),
            rec("/a/feb30.jpg", creation_time="2024-02-30"),
            rec("/a/month_only.jpg", creation_time="2024-08"),
            rec("/a/hour25.jpg", creation_time="2024-08-14T25:00:00"),
            rec("/a/tail.jpg", creation_time="2024-08-14T07:00:00 junk"),
            rec("/a/frac.jpg", creation_time="2024-08-14T07:00:00.123456+02:00"),
            rec("/a/yaml.jpg", creation_time="2024-08-14 07:00:00+00:00"),
        ],
        month="2024-08",
    )
    assert sorted(ids(out)) == ["/a/aug.jpg", "/a/frac.jpg", "/a/yaml.jpg"]
    assert reasons(out) == {
        p: "unknown_date"
        for p in (
            "/a/none.jpg",
            "/a/junk.jpg",
            "/a/bad.jpg",
            "/a/word.jpg",
            "/a/day32.jpg",
            "/a/feb30.jpg",
            "/a/month_only.jpg",
            "/a/hour25.jpg",
            "/a/tail.jpg",
        )
    }
    assert out["summary"]["not_matching_filters"] == 1
    assert out["summary"]["unknown_dates"] == 9


@pytest.mark.parametrize(
    "ct",
    [
        "2024-08-14T07:00:00Z",
        "2024-08-14T07:00:00+05",
        "2024-08-14T07:00:00+0530",
        "2024-08-14T07:00:00-05:30",
        "2024-08-14T07:00:00+23:59",
        "2024-08-14T07:00:00-00:00",
        "2024-08-14T07:00+14:00",
        "2024-08-14 07:00:00.5+00:00",
    ],
)
def test_valid_offsets_are_accepted(ct: str) -> None:
    assert selects.recorded_month({"creation_time": ct}) == "2024-08"


@pytest.mark.parametrize(
    "ct",
    [
        "2024-08-14T07:00:00+99:99",
        "2024-08-14T07:00:00+24:00",
        "2024-08-14T07:00:00+12:60",
        "2024-08-14T07:00:00-1260",
        "2024-08-14T07:00:00+24",
        "2024-08-14T07:00:00+5",
        "2024-08-14T07:00:00+05:3",
        "2024-08-14T07:00:00+05:30:00",
        "2024-08-14T07:00:00z",
    ],
)
def test_malformed_offsets_are_unknown(ct: str) -> None:
    assert selects.recorded_month({"creation_time": ct}) is None
    out = selects.select([rec("/a/x.jpg", creation_time=ct)], month="2024-08")
    assert out["photos"] == [] and reasons(out) == {"/a/x.jpg": "unknown_date"}


def test_keyword_is_exact_and_case_insensitive() -> None:
    out = selects.select(
        [
            rec("/a/yes.jpg"),
            rec("/a/partial.jpg", keywords=["migrations"]),
            rec("/a/garbled.jpg", keywords="migration"),
        ],
        keywords=["MIGRATION"],
    )
    assert ids(out) == ["/a/yes.jpg"]
    assert out["summary"]["not_matching_filters"] == 2


def test_limits_shortfall_and_videos() -> None:
    out = selects.select(
        [
            rec("/a/1.jpg"),
            rec("/a/2.jpg"),
            rec("/a/c.mov", media_type="video"),
            rec("/a/legacy.mov", media_type=None),
        ],
        n_photos=1,
        n_videos=5,
    )
    assert ids(out) == ["/a/1.jpg"]
    assert ids(out, "videos") == ["/a/c.mov", "/a/legacy.mov"]
    assert "legacy" in " ".join(out["videos"][1]["evidence"])
    s = out["summary"]
    assert s["photos"]["not_shown_over_limit"] == 1
    assert s["videos"]["shortfall"] == 3
    assert selects.select([rec("/a/1.jpg")], n_photos=0)["photos"] == []


def test_malformed_duplicate_and_unknown_type() -> None:
    out = selects.select(
        [
            "not a record",
            {"rating": "keep"},
            rec("/a/x.jpg"),
            rec("/a/x.jpg", user_rating="keep"),
            rec("/a/y.jpg", media_type="audio"),
            rec("/a/z.jpg", group="burst"),
            {
                "photos_uuid": "U1",
                "_sidecar_path": "/lib/U1.description.md",
                "media_type": "image",
                "rating": "keep",
            },
        ]
    )
    assert ids(out) == ["/a/x.jpg", "/lib/U1.description.md"]
    # The editor's rating beats a model-only copy of the same id.
    assert out["photos"][0]["rating_source"] == "editor"
    assert reasons(out) == {
        "#0": "malformed_record",
        "#1": "no_identifier",
        "/a/x.jpg": "duplicate_path",
        "/a/y.jpg": "unknown_media_type",
        "/a/z.jpg": "malformed_group",
    }


def g(gid: Any, primary: bool, kind: str = "burst") -> dict[str, Any]:
    return {"kind": kind, "id": gid, "primary": primary}


def test_groups_collapse_per_folder_and_raw_jpeg_pairs() -> None:
    out = selects.select(
        [
            rec("/d1/a.jpg", group=g("b1", True)),
            rec("/d1/b.jpg", group=g("b1", False)),
            rec("/d2/a.jpg", group=g("b1", True)),
            rec("/d3/p.CR3", group=g(7, True, "raw_jpeg")),
            rec("/d3/p.JPG", group=g(7, False, "raw_jpeg")),
        ]
    )
    assert ids(out) == ["/d1/a.jpg", "/d2/a.jpg", "/d3/p.CR3"]
    assert out["photos"][0]["alternates"] == ["/d1/b.jpg"]
    assert out["photos"][1]["alternates"] == []
    assert out["photos"][2]["group"] == {"kind": "raw_jpeg", "id": "7"}
    assert out["photos"][2]["alternates"] == ["/d3/p.JPG"]


def test_orphan_and_ambiguous_groups_are_not_guessed() -> None:
    out = selects.select(
        [
            rec("/d1/s1.jpg", group=g("b1", False)),
            rec("/d1/s2.jpg", group=g("b1", False)),
            rec("/d2/p1.jpg", group=g("b2", True)),
            rec("/d2/p2.jpg", group=g("b2", True)),
        ]
    )
    assert out["photos"] == []
    assert reasons(out) == {
        "/d1/s1.jpg": "group_primary_missing",
        "/d1/s2.jpg": "group_primary_missing",
        "/d2/p1.jpg": "group_ambiguous",
        "/d2/p2.jpg": "group_ambiguous",
    }


def test_editor_decisions_inside_a_group() -> None:
    out = selects.select(
        [
            rec("/d/p.jpg", group=g("b", True)),
            rec("/d/s1.jpg", group=g("b", False), user_rating="keep"),
            rec("/d/s2.jpg", group=g("b", False), user_rating="cull"),
            rec("/e/p.jpg", group=g("c", True), user_rating="cull"),
            rec("/e/s.jpg", group=g("c", False)),
        ]
    )
    assert ids(out) == ["/d/s1.jpg"]
    assert out["photos"][0]["alternates"] == ["/d/p.jpg"]
    assert "copied" in " ".join(out["photos"][0]["evidence"])
    assert reasons(out) == {
        "/d/s2.jpg": "editor_cull",
        "/e/p.jpg": "editor_cull",
        "/e/s.jpg": "group_primary_culled",
    }


@pytest.mark.parametrize("reverse", [False, True])
def test_incomplete_group_is_omitted_whole(reverse: bool) -> None:
    """A primary marked group.incomplete by an interrupted re-assessment is
    never evidence, and neither is any other member of its group."""
    inc = {**g("b", True), "incomplete": True}
    records = [
        rec("/d/p.jpg", group=inc),
        rec("/d/s1.jpg", group=g("b", False), user_rating="keep"),
        rec("/d/s2.jpg", group=g("b", False), user_rating="cull"),
        # The flag on one duplicate row is enough, whichever row is kept.
        rec("/e/p.jpg", group=g("c", True), user_rating="review"),
        rec("/e/p.jpg", group={**g("c", True), "incomplete": True}),
        rec("/e/s.jpg", group=g("c", False)),
        # A non-boolean flag is read cautiously, an explicit false is not.
        rec("/f/p.jpg", group={**g("x", True), "incomplete": "yes"}),
        rec("/h/p.jpg", group={**g("y", True), "incomplete": False}),
        rec("/h/s.jpg", group=g("y", False)),
    ]
    out = selects.select(records[::-1] if reverse else records)
    assert ids(out) == ["/h/p.jpg"]
    assert out["photos"][0]["alternates"] == ["/h/s.jpg"]
    assert reasons(out) == {
        "/d/p.jpg": "group_incomplete",
        "/d/s1.jpg": "group_incomplete",
        "/d/s2.jpg": "editor_cull",
        "/e/p.jpg": "group_incomplete",
        "/e/s.jpg": "group_incomplete",
        "/f/p.jpg": "group_incomplete",
    }
    assert out["summary"]["omitted_by_reason"]["duplicate_path"] == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_incomplete_copy_suppresses_ungrouped_winner(reverse: bool) -> None:
    """An ungrouped editor-keep copy outranks the incomplete grouped copy in
    deduplication, but the id is still never returned."""
    records = [
        rec("/d/p.jpg", group={**g("b", True), "incomplete": True}),
        rec("/d/p.jpg", user_rating="keep"),
        rec("/d/s.jpg", group=g("b", False)),
        rec("/e/c.jpg", group={**g("x", True), "incomplete": True}),
        rec("/e/c.jpg", user_rating="cull"),
        # The same group id in another folder is another, complete group.
        rec("/f/p.jpg", group=g("b", True)),
        rec("/f/s.jpg", group=g("b", False)),
    ]
    out = selects.select(records[::-1] if reverse else records)
    assert ids(out) == ["/f/p.jpg"]
    assert out["photos"][0]["alternates"] == ["/f/s.jpg"]
    assert reasons(out) == {
        "/d/p.jpg": "group_incomplete",
        "/d/s.jpg": "group_incomplete",
        "/e/c.jpg": "editor_cull",
    }


@pytest.mark.parametrize("reverse", [False, True])
def test_incomplete_alternate_in_another_group_suppresses_both(reverse: bool) -> None:
    """A stale alternate row marked incomplete whose winning copy names another
    group still suppresses its original group, primary included."""
    records = [
        rec("/d/p.jpg", group=g("b", True)),
        rec("/d/s.jpg", group={**g("b", False), "incomplete": True}),
        rec("/d/s.jpg", group=g("c", True), user_rating="keep"),
        rec("/d/t.jpg", group=g("c", False)),
        rec("/e/p.jpg", group=g("b", True)),
    ]
    out = selects.select(records[::-1] if reverse else records)
    assert ids(out) == ["/e/p.jpg"]
    assert reasons(out) == {
        "/d/p.jpg": "group_incomplete",
        "/d/s.jpg": "group_incomplete",
        "/d/t.jpg": "group_incomplete",
    }


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_alternate_copy_in_incomplete_group_suppresses_ungrouped_winner(
    order: tuple[int, ...],
) -> None:
    """Id /d/a is a plain alternate in incomplete burst b, and a stronger
    ungrouped editor-keep copy wins deduplication. It is still left out."""
    core = [
        rec("/d/p.jpg", group={**g("b", True), "incomplete": True}),
        rec("/d/a.jpg", group=g("b", False)),
        rec("/d/a.jpg", user_rating="keep"),
    ]
    # The same group id in another folder is another, complete group.
    safe = [rec("/e/p.jpg", group=g("b", True)), rec("/e/a.jpg", group=g("b", False))]
    out = selects.select([core[i] for i in order] + safe)
    assert ids(out) == ["/e/p.jpg"]
    assert out["photos"][0]["alternates"] == ["/e/a.jpg"]
    assert out["omitted"] == [
        {"id": "/d/a.jpg", "reason": "duplicate_path"},
        {"id": "/d/a.jpg", "reason": "group_incomplete"},
        {"id": "/d/p.jpg", "reason": "group_incomplete"},
    ]
    assert out["summary"]["omitted_by_reason"] == {
        "duplicate_path": 1,
        "group_incomplete": 2,
    }


@pytest.mark.parametrize("reverse", [False, True])
def test_incomplete_spreads_through_overlapping_groups_with_a_cycle(
    reverse: bool,
) -> None:
    """k1 -> x -> k2 -> y -> k3 -> z -> k1 is a cycle. Every id reachable from
    the incomplete primary is left out once, an editor cull keeps its reason,
    and unconnected groups in the same or another folder survive."""
    records = [
        rec("/m/p1.jpg", group={**g("k1", True), "incomplete": True}),
        rec("/m/x.jpg", group=g("k1", False)),
        rec("/m/x.jpg", group=g("k2", False)),
        rec("/m/p2.jpg", group=g("k2", True)),
        rec("/m/y.jpg", group=g("k2", False)),
        rec("/m/y.jpg", group=g("k3", True), user_rating="cull"),
        rec("/m/z.jpg", group=g("k3", False)),
        rec("/m/z.jpg", group=g("k1", False)),
        rec("/m/w.jpg", group=g("k3", False)),
        rec("/m/w.jpg", user_rating="keep"),
        rec("/m/q.jpg", group=g("k4", True)),
        rec("/m/r.jpg", group=g("k4", False)),
        rec("/n/p1.jpg", group=g("k1", True)),
    ]
    out = selects.select(records[::-1] if reverse else records)
    assert ids(out) == ["/m/q.jpg", "/n/p1.jpg"]
    assert out["photos"][0]["alternates"] == ["/m/r.jpg"]
    assert reasons(out) == {
        "/m/p1.jpg": "group_incomplete",
        "/m/x.jpg": "group_incomplete",
        "/m/p2.jpg": "group_incomplete",
        "/m/y.jpg": "editor_cull",
        "/m/z.jpg": "group_incomplete",
        "/m/w.jpg": "group_incomplete",
    }
    unique = [o["id"] for o in out["omitted"] if o["reason"] != "duplicate_path"]
    assert sorted(unique) == sorted(set(unique))
    assert out["summary"]["omitted_by_reason"] == {
        "duplicate_path": 4,
        "editor_cull": 1,
        "group_incomplete": 5,
    }


@pytest.mark.parametrize("order", ["forward", "reverse", "interleaved"])
def test_incomplete_with_bad_primary_still_links_its_group(order: str) -> None:
    """An interrupted row with a usable group id but a missing or malformed
    primary still taints its folder group, directly and through a linking
    row whose own primary is malformed. Unusable ids link nothing."""
    records = [
        # Seed with no primary. The valid primary q and keep s must not surface.
        rec("/d/p.jpg", group={"kind": "burst", "id": "b", "incomplete": True}),
        rec("/d/q.jpg", group=g("b", True)),
        rec("/d/s.jpg", group=g("b", False), user_rating="keep"),
        rec("/d/c.jpg", group=g("b", False), user_rating="cull"),
        # Seed with a string primary, linked to k2 by a row with primary None.
        rec("/t/p.jpg", group={**g("k1", True), "primary": "yes", "incomplete": 1}),
        rec("/t/x.jpg", group={"kind": "burst", "id": "k1", "primary": None}),
        rec("/t/x.jpg", group=g("k2", False), user_rating="keep"),
        rec("/t/p2.jpg", group=g("k2", True)),
        rec("/t/y.jpg", group=g("k2", False)),
        # Unusable ids join no group, so only the seed row itself is left out.
        rec("/b/e.jpg", group={"id": "", "primary": True, "incomplete": True}),
        rec("/b/f.jpg", group={"id": True, "incomplete": True}),
        rec("/b/n.jpg", group={"id": None, "primary": "x", "incomplete": True}),
        rec("/b/p.jpg", group=g("True", True)),
        rec("/b/s.jpg", group=g("True", False)),
        # The same ids in another folder are other, complete groups.
        rec("/e/p.jpg", group=g("b", True)),
        rec("/e/s.jpg", group=g("b", False)),
        rec("/f/p.jpg", group=g("k2", True)),
    ]
    if order == "reverse":
        records = records[::-1]
    elif order == "interleaved":
        records = records[1::2] + records[::2]
    out = selects.select(records)
    assert ids(out) == ["/b/p.jpg", "/e/p.jpg", "/f/p.jpg"]
    assert out["photos"][0]["alternates"] == ["/b/s.jpg"]
    assert out["photos"][1]["alternates"] == ["/e/s.jpg"]
    assert reasons(out) == {
        "/d/p.jpg": "group_incomplete",
        "/d/q.jpg": "group_incomplete",
        "/d/s.jpg": "group_incomplete",
        "/d/c.jpg": "editor_cull",
        "/t/p.jpg": "group_incomplete",
        "/t/x.jpg": "group_incomplete",
        "/t/p2.jpg": "group_incomplete",
        "/t/y.jpg": "group_incomplete",
        "/b/e.jpg": "group_incomplete",
        "/b/f.jpg": "group_incomplete",
        "/b/n.jpg": "group_incomplete",
    }
    surfaced = {i["id"] for i in out["photos"]}
    surfaced |= {a for i in out["photos"] for a in i["alternates"]}
    assert not surfaced & {"/d/q.jpg", "/d/s.jpg", "/t/x.jpg", "/t/p2.jpg"}


@pytest.mark.parametrize("reverse", [False, True])
def test_editor_cull_on_any_duplicate_wins(reverse: bool) -> None:
    records = [
        rec("/a/x.jpg", rating="keep"),
        rec("/a/x.jpg", rating="keep", user_rating="cull"),
        rec("/a/x.jpg", rating="keep", user_rating="keep"),
        rec("/a/y.jpg", rating="keep"),
        rec("/a/y.jpg", rating="keep", user_rating="cull", group="garbled"),
    ]
    out = selects.select(records[::-1] if reverse else records)
    assert out["photos"] == []
    assert out["omitted"] == [
        {"id": "/a/x.jpg", "reason": "duplicate_path"},
        {"id": "/a/x.jpg", "reason": "duplicate_path"},
        {"id": "/a/y.jpg", "reason": "duplicate_path"},
        {"id": "/a/x.jpg", "reason": "editor_cull"},
        {"id": "/a/y.jpg", "reason": "editor_cull"},
    ]


@pytest.mark.parametrize("reverse", [False, True])
def test_editor_cull_on_duplicate_group_member_wins(reverse: bool) -> None:
    records = [
        rec("/d/p.jpg", group=g("b", True)),
        rec("/d/s.jpg", group=g("b", False)),
        rec("/d/p.jpg", group=g("b", True), user_rating="cull"),
        rec("/e/p.jpg", group=g("c", True)),
        rec("/e/s.jpg", group=g("c", False), user_rating="keep"),
        rec("/e/s.jpg", group=g("c", False), user_rating="cull"),
    ]
    out = selects.select(records[::-1] if reverse else records)
    assert ids(out) == ["/e/p.jpg"]
    assert out["photos"][0]["alternates"] == []
    assert reasons(out) == {
        "/d/p.jpg": "editor_cull",
        "/d/s.jpg": "group_primary_culled",
        "/e/s.jpg": "editor_cull",
    }


def test_conflicting_duplicates_ignore_input_order() -> None:
    records = [
        rec("/a/x.jpg", rating="keep", _scene="Wide."),
        rec("/a/x.jpg", rating="review", _scene="Tight."),
        rec("/a/z.jpg", rating="keep", _scene="B."),
        rec("/a/z.jpg", rating="keep", _scene="A."),
    ]
    a = selects.select(records)
    b = selects.select(records[::-1])
    assert a["photos"] == b["photos"] and a["omitted"] == b["omitted"]
    x = next(i for i in a["photos"] if i["id"] == "/a/x.jpg")
    assert (x["rating"], x["scene"]) == ("review", "Tight.")
    assert "2 rows for this id" in " ".join(x["evidence"])


def test_real_query_output_from_synthetic_sidecars(tmp_path: Path) -> None:
    """fdx-query's run_query over temporary sidecars, serialized the way
    `fdx-query --json` does, feeds select(). No shell, no media decoding."""
    from framedex.query import Filters, run_query

    def sidecar(rel: str, front: str, body: str = "") -> None:
        media = tmp_path / rel
        media.parent.mkdir(parents=True, exist_ok=True)
        media.write_bytes(b"")
        (tmp_path / f"{rel}.description.md").write_text(
            f"---\n{front}---\n\n## Description\n\n{body}"
        )

    sidecar(
        "2024-08/IMG_1.jpg",
        "file: IMG_1.jpg\npath: 2024-08/IMG_1.jpg\nmedia_type: image\n"
        "rating: keep\ncreation_time: '2024-08-14T07:23:11'\n"
        "keywords: [Migration, river]\n",
        "**Scene:** Wildebeest at a river.\n",
    )
    # Legacy clip, no media_type and an unquoted YAML timestamp.
    sidecar(
        "2024-08/old.mov",
        "file: old.mov\npath: 2024-08/old.mov\nrating: review\n"
        "creation_time: 2024-08-15T06:00:00Z\nkeywords: [migration]\n",
    )
    sidecar(
        "2024-08/IMG_2.jpg",
        "file: IMG_2.jpg\npath: 2024-08/IMG_2.jpg\nmedia_type: image\n"
        "rating: keep\nuser_rating: cull\ncreation_time: '2024-08-14T07:24:00'\n"
        "keywords: [migration]\n",
    )
    sidecar(
        "2024-07/IMG_3.jpg",
        "file: IMG_3.jpg\npath: 2024-07/IMG_3.jpg\nmedia_type: image\n"
        "rating: keep\ncreation_time: '2024-07-01T09:00:00'\n"
        "keywords: [migration]\n",
    )
    records = json.loads(
        json.dumps(run_query(tmp_path, Filters()).records, default=str)
    )
    out = selects.select(records, month="2024-08", keywords=["migration"])
    root = tmp_path.resolve()
    assert ids(out) == [str(root / "2024-08/IMG_1.jpg")]
    assert out["photos"][0]["scene"] == "Wildebeest at a river."
    assert ids(out, "videos") == [str(root / "2024-08/old.mov")]
    assert "legacy" in " ".join(out["videos"][0]["evidence"])
    assert reasons(out) == {str(root / "2024-08/IMG_2.jpg"): "editor_cull"}
    assert out["summary"]["not_matching_filters"] == 1


@pytest.mark.parametrize("value", [".nan", ".inf", "-.inf"])
def test_one_non_finite_yaml_number_rejects_the_whole_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, value: str
) -> None:
    """fdx-query --json emits NaN or Infinity for a YAML .nan or .inf. One
    such number anywhere rejects the entire stream, valid records included."""
    from framedex.query import Filters, run_query

    for name, extra in (("ok", ""), ("bad", f"duration: {value}\n")):
        rel = f"2024-08/{name}.jpg"
        (tmp_path / "2024-08").mkdir(exist_ok=True)
        (tmp_path / rel).write_bytes(b"")
        (tmp_path / f"{rel}.description.md").write_text(
            f"---\nfile: {name}.jpg\npath: {rel}\nmedia_type: image\n"
            f"rating: keep\n{extra}---\n\n## Description\n\n"
        )
    stdin = json.dumps(run_query(tmp_path, Filters()).records, indent=2, default=str)
    assert "NaN" in stdin or "Infinity" in stdin
    code, out, err = run_cli(monkeypatch, capsys, stdin)
    assert code == 2 and out == "" and err.startswith("error: stdin rejected")


def test_deterministic_regardless_of_input_order() -> None:
    records = [rec(f"/a/{n}.jpg", creation_time=f"2024-08-1{n}") for n in range(5)]
    a = selects.select(records)
    b = selects.select(list(reversed(records)))
    assert a["photos"] == b["photos"]
    assert ids(a) == [f"/a/{n}.jpg" for n in range(5)]


def run_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, stdin: str, *argv: str
) -> tuple[int, str, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = selects.main(list(argv))
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_cli_end_to_end(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    data = json.dumps(
        [
            rec("/a/aug.jpg"),
            rec("/a/jul.jpg", creation_time="2024-07-01"),
            rec("/a/clip.mov", media_type="video"),
        ]
    )
    code, out, _ = run_cli(
        monkeypatch,
        capsys,
        data,
        "--month",
        "2024-08",
        "--keyword",
        "RIVER",
        "--photos",
        "3",
        "--videos",
        "0",
    )
    assert code == 0
    result = json.loads(out)
    assert set(result) == {"photos", "videos", "summary", "omitted"}
    assert ids(result) == ["/a/aug.jpg"]
    assert result["videos"] == []
    assert result["summary"]["photos"]["shortfall"] == 2


@pytest.mark.parametrize("stdin", ["{not json", '{"a": 1}'])
def test_cli_rejects_bad_input(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, stdin: str
) -> None:
    code, out, err = run_cli(monkeypatch, capsys, stdin)
    assert code == 2 and out == "" and "error" in err


SECRET = "IMG_PRIVATE_Holiday"


@pytest.mark.parametrize(
    "raw",
    [
        f'[{{"path": "/{SECRET}.jpg", "rating": 1{"0" * 5000}}}]'.encode(),
        f'[{{"path": "/{SECRET}.jpg", "rating": 1e999}}]'.encode(),
        f'[{{"path": "/{SECRET}.jpg", "rating": NaN}}]'.encode(),
        f'[{{"path": "/{SECRET}.jpg", "path": "/b.jpg"}}]'.encode(),
        b'[{"path": "/' + SECRET.encode() + b'\xff.jpg"}]',
        f'[{{"path": "/{SECRET}\\ud800.jpg"}}]'.encode(),
        b"[" * 100 + b'"' + SECRET.encode() + b'"' + b"]" * 100,
        b"[" * 100000,
        f"[{SECRET}]".encode(),
    ],
)
def test_cli_rejects_hostile_input_without_echo(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, raw: bytes
) -> None:
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw)))
    code = selects.main([])
    cap = capsys.readouterr()
    assert code == 2 and cap.out == ""
    assert cap.err.startswith("error: stdin rejected")
    assert SECRET not in cap.err and "\\xff" not in cap.err


@pytest.mark.parametrize(
    "argv",
    [["--month", "2024-8"], ["--photos", "-1"], ["--videos", "x"], ["--keyword", " "]],
)
def test_cli_rejects_bad_flags(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, argv: list[str]
) -> None:
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, capsys, "[]", *argv)
    assert e.value.code == 2


def test_docs_example_matches_behaviour(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    doc = (Path(__file__).parents[1] / "docs" / "selects.md").read_text()
    data = doc.split("echo '", 1)[1].split("' |", 1)[0]
    code, out, _ = run_cli(
        monkeypatch,
        capsys,
        data,
        "--month",
        "2024-08",
        "--keyword",
        "migration",
        "--photos",
        "5",
    )
    result = json.loads(out)
    assert code == 0 and ids(result) == ["/demo/a.jpg"]
    assert result["summary"]["photos"]["shortfall"] == 4
    assert reasons(result) == {
        "/demo/b.jpg": "editor_cull",
        "/demo/c.mov": "unknown_date",
    }
