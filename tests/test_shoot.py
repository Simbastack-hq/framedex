"""Tests for framedex.shoot. Hermetic: synthetic pictures in tmp_path, exiftool
is replaced, and the ranking module is a stand-in."""

from __future__ import annotations

import io
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from framedex import cull_previews, darktable, images, shoot

Image = pytest.importorskip("PIL.Image")

ORIENTATION = cull_previews.EXIF_ORIENTATION_TAG


def _picture(
    path: Path, color: tuple[int, int, int] = (200, 30, 30), **save: Any
) -> Path:
    fmt = "PNG" if path.suffix.lower() == ".png" else "JPEG"
    Image.new("RGB", (120, 80), color).save(path, fmt, **save)
    return path


def _rank(previews: dict[str, bytes], budget: int) -> list[dict[str, Any]]:
    """Last frame first, so the order cannot be mistaken for name order."""
    return [
        {"id": i, "reason": f"pick {i}", "sharpness": 1.5, "scene": "s1"}
        for i in sorted(previews, reverse=True)
    ]


@pytest.fixture(autouse=True)
def _tools(monkeypatch: pytest.MonkeyPatch) -> None:
    ranker = types.ModuleType("framedex.photo_rank")
    ranker.rank = _rank  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "framedex.photo_rank", ranker)
    monkeypatch.setattr("framedex.shoot.shutil.which", lambda _: "/usr/bin/exiftool")

    def extract(raw: Path, tmp: Path) -> Path | None:
        # The stand-in RAW holds a JPEG after a marker, or nothing.
        data = raw.read_bytes().removeprefix(b"RAW")
        out = tmp / "raw_preview.jpg"
        out.write_bytes(data)
        return out if data else None

    monkeypatch.setattr(images, "_extract_raw_preview", extract)
    monkeypatch.setattr(cull_previews, "raw_orientation", lambda _: None)


def _raw(path: Path, color: tuple[int, int, int] = (10, 90, 10)) -> Path:
    buf = io.BytesIO()
    Image.new("RGB", (120, 80), color).save(buf, "JPEG")
    path.write_bytes(b"RAW" + buf.getvalue())
    return path


@pytest.fixture
def src(tmp_path: Path) -> Path:
    folder = tmp_path / "shoot"
    folder.mkdir()
    return folder


def _payload(index: Path) -> dict[str, Any]:
    page = index.read_text(encoding="utf-8")
    start = page.index('id="fdx-shoot">') + len('id="fdx-shoot">')
    data: dict[str, Any] = json.loads(page[start : page.index("</script>", start)])
    return data


def _names(ids: list[str]) -> list[str]:
    return [Path(i).name for i in ids]


def test_one_folder_becomes_a_loaded_page(src: Path, tmp_path: Path) -> None:
    for n in range(8):
        _picture(src / f"IMG_{n}.JPG", (n * 20, 0, 0))
    _raw(src / "IMG_0.CR3")
    _picture(src / "edit.png")
    (src / "clip.mov").write_bytes(b"x")
    (src / ".hidden.jpg").write_bytes(b"x")
    (src / "sub").mkdir()
    _picture(src / "sub" / "deep.jpg")
    (src / "link.jpg").symlink_to(src / "IMG_1.JPG")
    (src / "broken.jpg").write_bytes(b"\xff\xd8\xff not a picture")
    (src / "empty.NEF").write_bytes(b"RAW")
    before = {
        p: (p.read_bytes(), p.stat().st_mtime_ns) for p in src.iterdir() if p.is_file()
    }

    result = shoot.run(src, tmp_path / "out")

    assert before == {
        p: (p.read_bytes(), p.stat().st_mtime_ns) for p in src.iterdir() if p.is_file()
    }
    data = _payload(result.index)
    manifest = data["manifest"]
    darktable.check_manifest(manifest)  # the Python twin of the page's own check
    photos = manifest["sheet"]["photos"]
    # Nine stacks in name order. The RAW leads its pair. A fifth is suggested.
    assert _names([p["id"] for p in photos])[:2] == ["IMG_0.CR3", "IMG_1.JPG"]
    assert _names(photos[0]["alternates"]) == ["IMG_0.JPG"]
    assert (result.stacks, result.frames, result.suggested) == (9, 10, 2)
    assert _names(manifest["suggested"]) == ["edit.png", "IMG_7.JPG"]
    assert {Path(g["id"]).name: g["reason"] for g in manifest["gaps"]} == {
        "clip.mov": "unsupported_format",
        ".hidden.jpg": "hidden_file",
        "sub": "not_a_regular_file",
        "link.jpg": "symlink",
        "broken.jpg": "preview_failed",
        "empty.NEF": "no_embedded_preview",
    }
    # Every frame has its own preview, and the private map leads to the original.
    out = result.index.parent
    assert out.stat().st_mode & 0o077 == 0
    on_disk = {p.stem for p in (out / "previews").iterdir()}
    assert set(data["previews"].values()) == on_disk
    assert len(on_disk) == 10
    ranking = json.loads((out / "ranking.json").read_text())
    assert "IMG_" not in json.dumps(ranking)
    frames = {
        f["id"]: f for f in json.loads((out / "frames.json").read_text())["frames"]
    }
    leaders = [frames[r["id"]]["path"] for r in ranking["ranked"]]
    assert leaders[:2] == manifest["suggested"]
    assert "img-src blob: data: 'self';" in result.index.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["turned.jpg", "turned.png"])
def test_stills_come_out_upright_small_and_clean(src: Path, name: str) -> None:
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    exif[0x010F] = "SyntheticCam"
    im = Image.new("RGB", (1200, 600), (255, 0, 0))
    im.paste((0, 0, 255), (0, 0, 600, 600))  # the left half, up once turned
    fmt = "PNG" if name.endswith("png") else "JPEG"
    im.save(src / name, fmt, exif=exif.tobytes(), icc_profile=b"synthetic-icc")
    out = Image.open(io.BytesIO(shoot.encode_still(src / name)))
    assert (out.format, out.size) == ("JPEG", (400, 800))
    red, _, blue = out.getpixel((200, 100))
    assert blue > 200 > 60 > red
    assert not out.getexif()
    assert "icc_profile" not in out.info


def test_hostile_names_stay_data(src: Path, tmp_path: Path) -> None:
    name = "<!--<script>alert(1)<&'\".jpg"
    _picture(src / name)
    _picture(src / "a\\b.jpg")
    result = shoot.run(src, tmp_path / "out")
    page = result.index.read_text(encoding="utf-8")
    assert "alert(1)" in page
    assert "<script>alert" not in page
    assert page.count("<script") == shoot.TEMPLATE.read_text("utf-8").count("<script")
    data = _payload(result.index)
    assert list(data["previews"]) == [str(src / name)]
    assert [g["reason"] for g in data["manifest"]["gaps"]] == ["name_not_usable"]


def test_same_names_with_other_pictures_never_share_a_fingerprint(
    src: Path, tmp_path: Path
) -> None:
    _picture(src / "IMG_1.png", (200, 30, 30))
    first = _payload(shoot.run(src, tmp_path / "a").index)
    again = _payload(shoot.run(src, tmp_path / "b").index)
    _picture(src / "IMG_1.png", (30, 200, 30))
    other = _payload(shoot.run(src, tmp_path / "c").index)

    sha = [darktable.fingerprint(d["manifest"]) for d in (first, again, other)]
    assert sha[0] == sha[1]  # the same shoot prepared again reopens its decisions
    assert sha[0] != sha[2]
    # A page copied next to another run's previews finds none of them.
    assert first["previews"].keys() == other["previews"].keys()
    assert not set(first["previews"].values()) & set(other["previews"].values())


def test_preview_bytes_stay_under_the_budget(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for n in range(4):
        _picture(src / f"{n}.jpg")
    calls: list[Path] = []

    def encode(path: Path) -> bytes:
        calls.append(path)
        return b"J" * 400_000

    monkeypatch.setattr(shoot, "encode_still", encode)
    result = shoot.run(src, tmp_path / "out", budget=99, max_mib=1)
    assert (result.frames, result.suggested) == (2, 2)
    assert [(Path(g["id"]).name, g["reason"]) for g in result.gaps] == [
        ("2.jpg", "preview_budget_full"),
        ("3.jpg", "preview_budget_full"),
    ]
    assert len(calls) == 3  # the last photo is never read
    assert "--max-mib" in shoot.format_result(result)


def test_refine_reorders_before_rendering(src: Path, tmp_path: Path) -> None:
    for n in range(3):
        _picture(src / f"{n}.jpg")

    def refine(previews: Any, ranked: Any, budget: int) -> Any:
        assert (sorted(previews), budget) == (["f0001", "f0002", "f0003"], 1)
        return [{**r, "reason": "seen"} for r in reversed(ranked)]

    result = shoot.run(src, tmp_path / "out", refine=refine)
    manifest = _payload(result.index)["manifest"]
    assert _names(manifest["suggested"]) == ["0.jpg"]
    assert manifest["sheet"]["photos"][0]["evidence"][0] == "seen"


@pytest.mark.parametrize(
    "change",
    [
        lambda rows: rows[:-1],
        lambda rows: [*rows, rows[0]],
        lambda rows: [{**r, "id": "f9999"} for r in rows],
        lambda rows: [{**r, "sharpness": float("nan")} for r in rows],
        lambda rows: [{"id": r["id"]} for r in rows],
    ],
)
def test_a_bad_ranking_is_refused(change: Any) -> None:
    rows = _rank({"f0001": b"", "f0002": b""}, 1)
    assert len(shoot.check_ranking(rows, ["f0001", "f0002"])) == 2
    with pytest.raises(shoot.ShootError):
        shoot.check_ranking(change(rows), ["f0001", "f0002"])


@pytest.mark.parametrize(
    ("error", "code"), [(KeyboardInterrupt(), 130), (OSError(28, "disk full"), 1)]
)
def test_a_stopped_run_leaves_nothing(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Any, code: int
) -> None:
    _picture(src / "a.jpg")

    def stop(*_: Any) -> None:
        raise error

    monkeypatch.setattr(shoot, "render_page", stop)  # previews already written
    out = tmp_path / "out"
    assert shoot.main([str(src), "--output", str(out)]) == code
    assert not out.exists()
    assert [p.name for p in src.iterdir()] == ["a.jpg"]


def test_refusals_write_nothing(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    assert shoot.main([str(src), "--output", str(out)]) == 2  # nothing to review
    _raw(src / "a.CR3")
    assert shoot.main([str(src), "--output", str(src / "in")]) == 2
    assert shoot.main([str(src), "--output", str(out), "--budget", "0"]) == 2
    monkeypatch.setattr("framedex.shoot.shutil.which", lambda _: None)
    assert shoot.main([str(src), "--output", str(out)]) == 2  # no exiftool
    monkeypatch.setitem(sys.modules, "framedex.photo_rank", None)
    assert shoot.main([str(src), "--output", str(out)]) == 2  # no ranking
    assert not out.exists()
    assert [p.name for p in src.iterdir()] == ["a.CR3"]
