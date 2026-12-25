"""Tests for framedex.catalogue. Hermetic: synthetic sidecars and stand-in bytes
for originals in tmp_path, no media, no network."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from framedex import catalogue
from framedex.catalogue import main, open_catalogue, refresh, shared_moments
from framedex.darktable import Refused
from framedex.pipeline import serialize_sidecar, sidecar_path


def _original(root: Path, rel: str, data: bytes) -> Path:
    media = root / rel
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(data)
    return media


def _standard(root: Path, rel: str, data: bytes, scene: str, **extra: Any) -> Path:
    """An original plus the sidecar fdx itself would write for it."""
    media = _original(root, rel, data)
    fm: dict[str, Any] = {
        "file": media.name,
        "duration_seconds": 90.0,
        "size_bytes": len(data),
        "path": rel,
        "rating": "keep",
        "keywords": ["travel"],
        **extra,
    }
    body = [("Description", f"**Scene:** {scene}")]
    return serialize_sidecar(sidecar_path(media), fm, media.name, body)


def _json_record(root: Path, name: str, body: str = "", **fields: Any) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    out = root / f"{name}.description.md"
    out.write_text(f"---\n{json.dumps(fields)}\n---\n{body}", encoding="utf-8")
    return out


def _drive(tmp_path: Path, where: str = "mnt/SSD", tag: str = "a") -> Path:
    """Three clips. Another tag gives the same names and sizes, other content."""
    root = tmp_path / where
    for i in range(3):
        _standard(
            root, f"day/clip{i}.MOV", f"{tag}{i}".encode() * 50, f"{tag} pier {i}"
        )
    return root


def _find(db: Path, *terms: str, **kw: Any) -> dict[str, Any]:
    with closing(open_catalogue(str(db))) as conn:
        return catalogue.search(conn, list(terms), **kw)


def _verify(db: Path, drive: str, path: str, root: Path) -> str:
    with closing(open_catalogue(str(db))) as conn:
        return str(catalogue.verify(conn, drive, path, str(root))["result"])


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "fdx.db"


# --- what is stored --------------------------------------------------------


def test_standard_sidecar_is_searchable_offline_without_private_fields(
    tmp_path: Path, db: Path
) -> None:
    root = tmp_path / "ssd"
    media = _original(root, "trip/a.MOV", b"clip")
    fm = {
        "path": str(media),  # an old sidecar with an absolute path
        "size_bytes": 4,
        "duration_seconds": 90.0,
        "user_rating": "review",
        "rating": "keep",
        "user_note": "SECRETNOTE",
        "location": {"lat": 12.3456, "lon": 65.4321, "place": "SECRETPLACE"},
        "faces": [{"cluster_id": "SECRETFACE"}],
        "notable_timestamp": "00:42",
    }
    body = [
        ("Description", "**Scene:** An elephant at a pier."),
        ("Transcript (en, 1 speakers)", "[SPEAKER_00] (00:01:05) look at the splash"),
        ("My notes", "SECRETSECTION"),
    ]
    serialize_sidecar(sidecar_path(media), fm, "a.MOV", body)
    refresh(str(root), str(db), label="SSD A")
    shutil.rmtree(root)  # the drive is gone

    hit = _find(db, "elephant")["results"][0]
    assert hit["relative_path"] == "trip/a.MOV"
    assert (hit["rating"], hit["rating_source"]) == ("review", "user")
    # A whole-clip description proves no time, and neither do the model's guess
    # of a notable moment or the start-only transcript block.
    assert (hit["match"], hit["moments"]) == ("time_unknown", [])
    speech = _find(db, "splash")["results"][0]
    assert (speech["match"], speech["moments"]) == ("time_unknown", [])
    assert speech["evidence"] == [
        {"kind": "speech", "start": 65.0, "end": None, "text": "look at the splash"}
    ]
    raw = db.read_bytes()
    for private in (b"SECRET", b"12.34", b"65.43", b"SPEAKER", str(tmp_path).encode()):
        assert private not in raw
    assert stat.S_IMODE(db.stat().st_mode) == 0o600


def test_events_in_different_parts_of_a_clip_are_not_simultaneous(
    tmp_path: Path, db: Path
) -> None:
    _json_record(
        tmp_path / "ssd",
        "r1",
        relative_path="a.MOV",
        duration_seconds=100,
        description="An elephant, later a splash and a boat",
        selected_seconds=[2.0, 61.5],
        visual=[
            {"start": 0, "end": 10, "text": "elephant"},
            {"start": 55.25, "end": 70, "text": "boat"},
        ],
        speech=[
            {"start": 10, "end": 12, "text": "a bird"},
            {"start": 60, "end": 65, "text": "what a splash"},
            {"start": 90, "end": 400, "text": "thunder"},  # past the clip's end
        ],
    )
    out = refresh(str(tmp_path / "ssd"), str(db), label="A")
    assert out["unusable_timings"] == 1

    apart = _find(db, "elephant", "splash")["results"][0]
    assert (apart["match"], apart["moments"]) == ("no_shared_time", [])
    assert apart["sampled_seconds"] == [2.0, 61.5]
    touching = _find(db, "elephant", "bird")["results"][0]
    assert touching["match"] == "no_shared_time"
    together = _find(db, "boat", "splash", timed_only=True)["results"][0]
    assert together["moments"] == [{"start": 60.0, "end": 65.0}]
    assert _find(db, "thunder")["results"][0]["match"] == "time_unknown"
    assert _find(db, "elephant", "splash", timed_only=True)["total"] == 0
    assert _find(db, "phant")["total"] == 0  # words match from their start


def test_shared_moments_merges_adjacent_labels_of_one_term() -> None:
    assert shared_moments([[(0, 5), (5, 9)], [(2, 8)]]) == [(2, 8)]
    assert shared_moments([[(0, 5)], []]) == []


def test_unusable_sidecars_are_reported_and_never_escape(
    tmp_path: Path, db: Path
) -> None:
    root = tmp_path / "ssd"
    outside = _standard(tmp_path / "elsewhere", "x.MOV", b"x", "outside")
    _standard(root, "ok.MOV", b"ok", "fine")
    for i, bad in enumerate(["../x.MOV", "/etc/x.MOV", "a/./b", "C:/x", "a\\b", 7]):
        _json_record(root, f"bad{i}", relative_path=bad, description="escape")
    _json_record(root, "abs", path="/other/disk/z.MOV", description="escape")
    (root / "broken.description.md").write_text("---\n{not json\n---\n")
    (root / "big.description.md").write_bytes(b"x" * (catalogue.MAX_SIDECAR_BYTES + 1))
    (root / "link.description.md").symlink_to(outside)
    (root / "linked").symlink_to(outside.parent)
    (root / "._ok.MOV.description.md").write_bytes(b"\x00\x05\x16\x07")

    out = refresh(str(root), str(db), label="A")
    assert (out["records"], out["skipped"]) == (1, 11)
    assert _find(db, "escape")["total"] == 0
    assert _find(db, "outside")["total"] == 0
    assert _find(db, "fine")["incomplete_drives"] == [out["drive_id"]]


@pytest.mark.parametrize(
    "line",
    [
        'a: !!int ""',
        'a: !!float ""',
        'a: !!bool "maybe"',
        'a: !!timestamp "soon"',
        "a: 2024-99-99",
        "a: " + "1:" * 200 + "1.5",  # base 60, beyond the float range
        r'a: "\UFFFFFFFF"',
        r'description: "escape \ud800"',  # loads, but cannot be stored as text
    ],
)
def test_a_value_yaml_cannot_build_skips_only_that_sidecar(
    tmp_path: Path, db: Path, line: str
) -> None:
    root = tmp_path / "ssd"
    _standard(root, "ok.MOV", b"ok", "fine")
    (root / "bad.description.md").write_text(
        f"---\nrelative_path: bad.MOV\nkeywords: [escape]\n{line}\n---\n"
    )
    out = refresh(str(root), str(db), label="A")
    assert (out["records"], out["skipped"]) == (1, 1)
    assert out["skipped_sidecars"][0]["path"] == "bad.description.md"
    assert _find(db, "escape")["total"] == 0
    assert _find(db, "fine")["incomplete_drives"] == [out["drive_id"]]


# --- identity of originals -------------------------------------------------


def test_verify_needs_a_hash_and_survives_a_remount(tmp_path: Path, db: Path) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="SSD")["drive_id"]
    assert _verify(db, ident, "day/clip0.MOV", root) == "size_only"

    refresh(str(root), str(db), drive=ident, hash_originals=True)
    kept = refresh(str(root), str(db), drive=ident, label="Renamed")
    assert (kept["drive_id"], kept["label"], kept["hashed"]) == (ident, "Renamed", 3)

    # Another disk takes the old mount point with the same names and sizes.
    moved = root.rename(tmp_path / "SSD 1")
    imposter = _drive(tmp_path, tag="b")
    assert _verify(db, ident, "day/clip0.MOV", moved) == "verified"
    assert _verify(db, ident, "day/clip0.MOV", imposter) == "different"

    (moved / "day/clip1.MOV").unlink()
    assert _verify(db, ident, "day/clip1.MOV", moved) == "missing"
    (moved / "day/clip1.MOV").symlink_to(moved / "day/clip2.MOV")
    assert _verify(db, ident, "day/clip1.MOV", moved) == "blocked"
    (moved / "day").rename(tmp_path / "real")
    (moved / "day").symlink_to(tmp_path / "real")
    assert _verify(db, ident, "day/clip0.MOV", moved) == "blocked"
    with pytest.raises(Refused, match="no such path"):
        _verify(db, ident, "../SSD 1/day/clip0.MOV", moved)


def test_wrong_disk_with_the_same_name_cannot_replace_a_snapshot(
    tmp_path: Path, db: Path
) -> None:
    root = _drive(tmp_path)
    first = refresh(str(root), str(db), label="SSD")["drive_id"]
    root.rename(tmp_path / "away")
    other = _drive(tmp_path, tag="b")
    before = db.read_bytes()
    with pytest.raises(Refused, match="0 of 3"):
        refresh(str(other), str(db), drive=first)
    assert db.read_bytes() == before

    # The same label is fine. The two drives stay apart by id.
    second = refresh(str(other), str(db), label="SSD")["drive_id"]
    assert second != first
    assert {r["drive_id"] for r in _find(db, "pier")["results"]} == {first, second}
    assert _find(db, "pier", drive=first)["total"] == 3
    # Cataloguing a known drive again under a new id would duplicate it.
    with pytest.raises(Refused, match=first):
        refresh(str(tmp_path / "away"), str(db), label="Again")


def _copied(tmp_path: Path) -> tuple[Path, Path]:
    """Two folders with byte-identical sidecars and equal sizes, other originals."""
    first, second = tmp_path / "first", tmp_path / "second"
    for name in ("one.mov", "two.mov"):
        _standard(first, name, b"A" * 64 + name.encode(), f"heron {name}")
    shutil.copytree(first, second)
    for name in ("one.mov", "two.mov"):
        (second / name).write_bytes(b"B" * 64 + name.encode())
    return first, second


def test_copied_sidecars_never_vouch_for_other_bytes(tmp_path: Path, db: Path) -> None:
    first, second = _copied(tmp_path)
    ident = refresh(str(first), str(db), label="A", hash_originals=True)["drive_id"]

    def verdicts() -> tuple[str, str]:
        return _verify(db, ident, "one.mov", first), _verify(
            db, ident, "one.mov", second
        )

    before = db.read_bytes()
    for target in ({"drive": ident}, {"drive": ident}, {"label": "B"}):
        with pytest.raises(Refused, match="2 originals"):
            refresh(str(second), str(db), hash_originals=True, **target)
    assert db.read_bytes() == before
    # Without --hash nothing new is known, so the old hash stays and still tells.
    refresh(str(second), str(db), drive=ident)
    assert verdicts() == ("verified", "different")
    with pytest.raises(Refused, match="2 originals"):
        refresh(str(second), str(db), drive=ident, hash_originals=True)

    # Confirming accepts the folder, not the claim that its text fits. Repeating
    # the refresh in any form does not wash that away.
    for hashed, confirmed in (
        (True, True),
        (True, False),
        (False, False),
        (True, True),
    ):
        out = refresh(
            str(second),
            str(db),
            drive=ident,
            hash_originals=hashed,
            confirmed=confirmed,
        )
        assert out["originals"] == {"changed": 2}
        assert verdicts() == ("verified", "different")
    hit = _find(db, "heron")["results"][0]
    assert (hit["rating"], hit["rating_source"], hit["same_bytes_at"]) == (
        None,
        None,
        [],
    )
    assert _find(db, "heron", rating="keep")["total"] == 0
    assert "earlier version" in catalogue.format_search(_find(db, "heron"))

    # The real originals clear it.
    out = refresh(str(first), str(db), drive=ident, hash_originals=True)
    assert out["originals"] == {"present": 2}
    assert _find(db, "heron", rating="keep")["total"] == 2


def test_a_second_copy_with_other_bytes_is_flagged_under_its_own_id(
    tmp_path: Path, db: Path
) -> None:
    first, second = _copied(tmp_path)
    one = refresh(str(first), str(db), label="A", hash_originals=True)["drive_id"]
    two = refresh(str(second), str(db), label="B", hash_originals=True, confirmed=True)[
        "drive_id"
    ]
    assert _verify(db, two, "one.mov", second) == "different"
    assert main(["purge", "--db", str(db), "--drive", one]) == 0
    out = refresh(str(second), str(db), drive=two, hash_originals=True)
    assert out["originals"] == {"changed": 2}


def test_one_replaced_original_is_refused_although_the_rest_match(
    tmp_path: Path, db: Path
) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="A", hash_originals=True)["drive_id"]
    clip = root / "day/clip0.MOV"
    clip.write_bytes(b"zz" * 50)
    with pytest.raises(Refused, match=r"1 original .*day/clip0\.MOV"):
        refresh(str(root), str(db), drive=ident, hash_originals=True)
    out = refresh(str(root), str(db), drive=ident, hash_originals=True, confirmed=True)
    assert out["originals"] == {"changed": 1, "present": 2}

    # Indexing the new bytes writes a sidecar that can describe them. An edited
    # copy of the old one looks the same from here, so it is confirmed once.
    _standard(root, "day/clip0.MOV", b"zz" * 50, "re-export")
    with pytest.raises(Refused, match="1 original "):
        refresh(str(root), str(db), drive=ident, hash_originals=True)
    refresh(str(root), str(db), drive=ident, hash_originals=True, confirmed=True)
    out = refresh(str(root), str(db), drive=ident, hash_originals=True)
    assert out["originals"] == {"present": 3}
    assert _verify(db, ident, "day/clip0.MOV", root) == "verified"


def test_a_sidecar_that_was_ignored_for_a_while_keeps_its_original(
    tmp_path: Path, db: Path
) -> None:
    root, _ = _copied(tmp_path)
    ident = refresh(str(root), str(db), label="A", hash_originals=True)["drive_id"]
    sidecar = sidecar_path(root / "one.mov")
    hidden = sidecar.rename(root / ".hidden")
    out = refresh(str(root), str(db), drive=ident, hash_originals=True)
    assert out["records"] == 1
    hidden.rename(sidecar)
    (root / "one.mov").write_bytes(b"C" * 64 + b"one.mov")
    with pytest.raises(Refused, match="1 original "):
        refresh(str(root), str(db), drive=ident, hash_originals=True)
    refresh(str(root), str(db), drive=ident, hash_originals=True, confirmed=True)
    assert _verify(db, ident, "one.mov", root) == "different"
    assert _verify(db, ident, "two.mov", root) == "verified"


def _rate(sidecar: Path, rating: str) -> None:
    text = sidecar.read_text(encoding="utf-8")
    assert "rating: keep" in text
    sidecar.write_text(
        text.replace("rating: keep", f"rating: {rating}"), encoding="utf-8"
    )


@pytest.mark.parametrize("gap", [False, True])
def test_an_edited_sidecar_does_not_drop_the_hash_of_its_path(
    tmp_path: Path, db: Path, gap: bool
) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="A", hash_originals=True)["drive_id"]
    clip = root / "day/clip0.MOV"
    sidecar = sidecar_path(clip)
    clip.write_bytes(b"zz" * 50)  # other bytes, same size
    if gap:
        hidden = sidecar.rename(root / ".hidden")
        assert refresh(str(root), str(db), drive=ident)["records"] == 2
        assert b"clip0" not in db.read_bytes()  # what is remembered is no text
        hidden.rename(sidecar)
    _rate(sidecar, "review")
    refresh(str(root), str(db), drive=ident)
    assert _verify(db, ident, "day/clip0.MOV", root) == "different"
    before = db.read_bytes()
    with pytest.raises(Refused, match=r"1 original .*day/clip0\.MOV"):
        refresh(str(root), str(db), drive=ident, hash_originals=True)
    assert db.read_bytes() == before

    # The refresh without a hash made no claim, so a confirmed one still can.
    out = refresh(str(root), str(db), drive=ident, hash_originals=True, confirmed=True)
    assert out["originals"] == {"present": 3}
    assert _verify(db, ident, "day/clip0.MOV", root) == "verified"


@pytest.mark.parametrize("new", [b"zz" * 50, b"another size"])
@pytest.mark.parametrize("edited", [False, True])
def test_a_changed_mark_outlives_gaps_edits_and_missing_files(
    tmp_path: Path, db: Path, new: bytes, edited: bool
) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="A", hash_originals=True)["drive_id"]
    clip = root / "day/clip0.MOV"
    sidecar = sidecar_path(clip)
    old = clip.read_bytes()
    clip.write_bytes(new)
    refresh(str(root), str(db), drive=ident, hash_originals=True, confirmed=True)

    def still_changed() -> None:
        out = refresh(str(root), str(db), drive=ident)
        assert out["originals"] == {"changed": 1, "present": 2}
        hit = _find(db, "clip0")["results"][0]
        assert (hit["rating"], hit["rating_source"]) == (None, None)

    hidden = sidecar.rename(root / ".hidden")
    assert refresh(str(root), str(db), drive=ident)["records"] == 2
    hidden.rename(sidecar)
    if edited:
        _rate(sidecar, "review")
    still_changed()
    clip.unlink()
    still_changed()
    clip.write_bytes(new)
    still_changed()
    assert _verify(db, ident, "day/clip0.MOV", root) == "different"

    # The described original settles it, also for an edited sidecar.
    clip.write_bytes(old)
    assert _verify(db, ident, "day/clip0.MOV", root) == "verified"
    still_changed()
    out = refresh(str(root), str(db), drive=ident, hash_originals=True)
    assert out["originals"] == {"present": 3}
    rating = "review" if edited else "keep"
    assert _find(db, "clip0")["results"][0]["rating"] == rating


def test_a_new_index_replaces_an_original_only_with_a_confirmed_hash(
    tmp_path: Path, db: Path
) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="A", hash_originals=True)["drive_id"]
    _standard(root, "day/clip0.MOV", b"re-exported", "new cut")
    with pytest.raises(Refused, match="1 original "):
        refresh(str(root), str(db), drive=ident)
    # Confirmed without a hash, there is no new identity to record yet.
    out = refresh(str(root), str(db), drive=ident, confirmed=True)
    assert out["originals"] == {"changed": 1, "present": 2}
    with pytest.raises(Refused, match="1 original "):
        refresh(str(root), str(db), drive=ident, hash_originals=True)
    refresh(str(root), str(db), drive=ident, hash_originals=True, confirmed=True)
    out = refresh(str(root), str(db), drive=ident)
    assert out["originals"] == {"present": 3}
    assert _find(db, "new cut", rating="keep")["total"] == 1
    assert _verify(db, ident, "day/clip0.MOV", root) == "verified"


def test_same_names_copies_stale_and_missing_originals(
    tmp_path: Path, db: Path
) -> None:
    root = tmp_path / "ssd"
    _standard(root, "a/IMG.MOV", b"same", "heron one")
    _standard(root, "b/IMG.MOV", b"same", "heron two")
    _standard(root, "c/IMG.MOV", b"old", "heron three")
    (root / "c/IMG.MOV").write_bytes(b"re-exported")
    _standard(root, "d/IMG.MOV", b"gone", "heron four")
    (root / "d/IMG.MOV").unlink()
    _json_record(root, "e", relative_path="e.MOV", description="heron five")
    _original(root, "e.MOV", b"no recorded size")

    out = refresh(str(root), str(db), label="A", hash_originals=True)
    states = {"changed": 1, "missing": 1, "present": 2, "size_unknown": 1}
    assert (out["originals"], out["hashed"]) == (states, 3)
    hits = {r["relative_path"]: r for r in _find(db, "heron")["results"]}
    assert len(hits) == 5
    assert [c["relative_path"] for c in hits["a/IMG.MOV"]["same_bytes_at"]] == [
        "b/IMG.MOV"
    ]
    assert hits["c/IMG.MOV"]["same_bytes_at"] == []
    # The changed file is not accepted as the original the sidecar describes.
    assert _verify(db, out["drive_id"], "c/IMG.MOV", root) == "different"


@pytest.mark.parametrize(
    "stored",
    ["A.mov", "day/A.mov", "ssd/day/A.mov", "night/A.mov", "/old/disk/A.mov"],
)
def test_a_missing_original_is_never_replaced_by_a_namesake(
    tmp_path: Path, db: Path, stored: str
) -> None:
    root = tmp_path / "ssd"
    clip = root / "day/A.mov"
    _standard(root, "day/A.mov", b"original", "owl", path=stored)
    _standard(root, "B.mov", b"hello", "falcon")
    away = clip.rename(tmp_path / "away.mov")
    # Unrelated files of the same name and size, also where `path` points.
    for rel in {"A.mov", stored.lstrip("/")} - {"day/A.mov"}:
        _original(root, rel, b"wrongone")

    def owl() -> tuple[str, str, bool]:
        hit = _find(db, "owl")["results"][0]
        return hit["relative_path"], hit["original_at_refresh"], hit["original_hashed"]

    ident = refresh(str(root), str(db), label="A", hash_originals=True)["drive_id"]
    assert owl() == ("day/A.mov", "missing", False)
    assert _verify(db, ident, "day/A.mov", root) == "missing"

    # The same holds when the drive comes back with and then without the file.
    away.rename(clip)
    refresh(str(root), str(db), drive=ident, hash_originals=True)
    assert _verify(db, ident, "day/A.mov", root) == "verified"
    clip.unlink()
    refresh(str(root), str(db), drive=ident, hash_originals=True)
    assert owl() == ("day/A.mov", "missing", True)
    assert _verify(db, ident, "day/A.mov", root) == "missing"


def test_a_sidecar_under_another_name_needs_its_original_or_relative_path(
    tmp_path: Path, db: Path
) -> None:
    root = tmp_path / "ssd"
    _standard(root, "B.mov", b"hello", "falcon")
    _original(root, "old.mov", b"wrongone")
    _standard(root, "new.mov", b"original", "owl", path="old.mov").rename(
        root / "renamed.mov.description.md"
    )
    out = refresh(str(root), str(db), label="A", hash_originals=True)
    assert (out["records"], out["skipped"]) == (1, 1)
    assert "ambiguous" in out["skipped_sidecars"][0]["reason"]

    # Renamed together, the file next to the sidecar is the original.
    (root / "new.mov").rename(root / "renamed.mov")
    out = refresh(str(root), str(db), drive=out["drive_id"], hash_originals=True)
    assert (out["records"], out["skipped"]) == (2, 0)
    assert _find(db, "owl")["results"][0]["relative_path"] == "renamed.mov"


def test_duplicate_and_conflicting_sidecars_for_one_original(
    tmp_path: Path, db: Path
) -> None:
    root = tmp_path / "ssd"
    for name in ("x1", "x2"):
        _json_record(root, name, relative_path="x.MOV", description="owl")
    for name in ("y1", "y2", "y3"):
        _json_record(root, name, relative_path="y.MOV", description=f"fox {name}")
    out = refresh(str(root), str(db), label="A")
    assert (out["records"], out["duplicates"], out["skipped"]) == (1, 1, 3)
    assert _find(db, "owl")["total"] == 1
    assert _find(db, "fox")["total"] == 0


# --- the catalogue file ----------------------------------------------------


@pytest.mark.parametrize("error", [KeyboardInterrupt, sqlite3.OperationalError])
def test_interrupted_refresh_keeps_the_old_snapshot(
    tmp_path: Path,
    db: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: type[BaseException],
) -> None:
    root = _drive(tmp_path)

    def stop(conn: sqlite3.Connection) -> int:
        raise error("stop")  # after every row was replaced, before the commit

    with monkeypatch.context() as m:
        m.setattr(catalogue, "_size", stop)
        with pytest.raises(error):
            refresh(str(root), str(db), label="SSD")
    assert [p.name for p in tmp_path.iterdir()] == ["mnt"]  # nothing half made

    ident = refresh(str(root), str(db), label="SSD")["drive_id"]
    _standard(root, "day/new.MOV", b"new", "pier new")
    with monkeypatch.context() as m:
        m.setattr(catalogue, "_size", stop)
        with pytest.raises(error):
            refresh(str(root), str(db), drive=ident)
    assert _find(db, "pier")["total"] == 3
    refresh(str(root), str(db), drive=ident)
    assert _find(db, "pier")["total"] == 4


def test_low_budget_refuses_and_changes_nothing(tmp_path: Path, db: Path) -> None:
    root = _drive(tmp_path)
    with pytest.raises(Refused, match="limit"):
        refresh(str(root), str(db), label="SSD", max_bytes=4096)
    assert not db.exists()

    budget = 80 * 1024
    ident = refresh(str(root), str(db), label="SSD", max_bytes=budget)["drive_id"]
    # Fits the early text estimate, but not the file. SQLite stops it.
    text = "pier " + "w" * 70_000
    _json_record(root, "long", relative_path="long.MOV", description=text)
    with pytest.raises(Refused, match="limit"):
        refresh(str(root), str(db), drive=ident, max_bytes=budget)
    assert _find(db, "pier")["total"] == 3
    assert db.stat().st_size <= budget


def test_purge_removes_text_and_a_rebuild_keeps_the_id(
    tmp_path: Path, db: Path
) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="SSD")["drive_id"]
    other = refresh(str(_drive(tmp_path, "two", "b")), str(db), label="B")["drive_id"]
    assert b"a pier 1" in db.read_bytes()
    assert main(["purge", "--db", str(db), "--drive", ident]) == 0
    assert b"a pier 1" not in db.read_bytes()
    assert {r["drive_id"] for r in _find(db, "pier")["results"]} == {other}

    with pytest.raises(Refused, match="--label"):
        refresh(str(root), str(db), drive=ident)
    db.unlink()  # disposable: rebuilt from the sidecars under the same id
    assert refresh(str(root), str(db), drive=ident, label="SSD")["drive_id"] == ident


def test_unrelated_and_other_version_files_are_left_alone(
    tmp_path: Path, db: Path
) -> None:
    root = _drive(tmp_path)
    text = tmp_path / "notes.txt"
    text.write_text("mine")
    foreign = tmp_path / "foreign.db"
    with closing(sqlite3.connect(foreign)) as conn:
        conn.execute("CREATE TABLE t (x)")
    refresh(str(root), str(db), label="SSD")
    link = tmp_path / "link.db"
    link.symlink_to(db)
    newer = tmp_path / "newer.db"
    shutil.copy(db, newer)
    with closing(sqlite3.connect(newer)) as conn:
        conn.execute("PRAGMA user_version=99")
    for path in (text, foreign, link, newer):
        before = path.read_bytes()
        with pytest.raises(Refused):
            refresh(str(root), str(path), label="SSD")
        assert path.read_bytes() == before
    with pytest.raises(Refused, match="outside"):
        refresh(str(root), str(root / "fdx.db"), label="SSD")


def test_unmounted_folder_never_empties_a_snapshot(tmp_path: Path, db: Path) -> None:
    root = _drive(tmp_path)
    ident = refresh(str(root), str(db), label="SSD")["drive_id"]
    shutil.rmtree(root)
    root.mkdir()
    with pytest.raises(Refused, match="mounted"):
        refresh(str(root), str(db), drive=ident, confirmed=True)
    assert _find(db, "pier")["total"] == 3


def test_command_line_round_trip_leaves_the_drive_untouched(
    tmp_path: Path, db: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _drive(tmp_path)

    def tree() -> dict[str, tuple[bytes, int]]:
        files = [p for p in root.rglob("*") if p.is_file()]
        return {str(p): (p.read_bytes(), os.stat(p).st_mtime_ns) for p in files}

    before = tree()
    at = ["--db", str(db)]
    assert main(["search", "pier", *at]) == 2  # opt-in: no catalogue yet
    assert not db.exists()
    capsys.readouterr()
    assert main(["refresh", str(root), *at, "--label", "SSD", "--hash", "--json"]) == 0
    ident = json.loads(capsys.readouterr().out)["drive_id"]
    assert main(["search", "pier", *at, "--limit", "2"]) == 0
    out = capsys.readouterr().out
    assert "day/clip0.MOV" in out
    assert "2 of 3 matches shown" in out
    assert main(["list", *at]) == 0
    assert ident in capsys.readouterr().out
    check = ["verify", str(root), *at, "--drive", ident, "--path"]
    assert main([*check, "day/clip0.MOV"]) == 0
    assert main([*check, "day/none.MOV"]) == 2
    assert tree() == before
    (root / "day/clip0.MOV").write_bytes(b"zz" * 50)
    assert main([*check, "day/clip0.MOV"]) == 1
