"""Tests for framedex.cull_previews. Hermetic: exiftool is mocked, Pillow is
used only when installed, inputs are synthetic bytes in tmp_path."""

from __future__ import annotations

import io
import os
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from framedex import cull_previews, images
from framedex.cull_previews import Report, UsageError


def _fake_extract(calls: list[Path] | None = None) -> Any:
    """Writes a stand-in JPEG into the temp dir, like images._extract_raw_preview."""

    def extract(raw: Path, tmp: Path) -> Path | None:
        if calls is not None:
            calls.append(tmp)
        out = tmp / "raw_preview.jpg"
        out.write_bytes(b"embedded:" + raw.name.encode("utf-8", "surrogateescape"))
        return out

    return extract


def _fake_encode(size: int = 10) -> Any:
    def encode(embedded: Path, raw: Path) -> bytes:
        assert embedded.read_bytes().startswith(b"embedded:")
        return b"J" * size

    return encode


def _shoot(tmp_path: Path, names: list[str]) -> Path:
    src = tmp_path / "shoot"
    src.mkdir()
    for name in names:
        (src / name).write_bytes(b"RAW-" + name.encode())
    return src


def _out(tmp_path: Path) -> Path:
    out = tmp_path / "previews"
    out.mkdir()
    return out


# --- discovery -------------------------------------------------------------


def test_only_regular_raw_files_directly_inside_are_read(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["A.CR3", "b.nef", "c.jpg", "clip.mov", ".hidden.CR3"])
    (src / "sub").mkdir()
    (src / "sub" / "deep.CR3").write_bytes(b"x")
    outside = tmp_path / "outside.CR3"
    outside.write_bytes(b"x")
    (src / "link.CR3").symlink_to(outside)
    out = _out(tmp_path)

    report = cull_previews.make_previews(
        src, out, 10**6, extract=_fake_extract(), encode=_fake_encode()
    )

    assert report.written == ["A.CR3", "b.nef"]
    assert sorted(p.name for p in out.iterdir()) == ["A.CR3.jpg", "b.nef.jpg"]
    assert (report.symlinks, report.not_regular, report.hidden, report.not_raw) == (
        1,
        1,
        1,
        2,
    )


def test_raw_extensions_come_from_the_indexer() -> None:
    assert ".cr3" in images.RAW_EXTENSIONS
    assert ".dng" in images.RAW_EXTENSIONS


def test_originals_are_untouched(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["A.CR3", "B.ARW"])
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in src.iterdir()}
    cull_previews.make_previews(
        src, _out(tmp_path), 10**6, extract=_fake_extract(), encode=_fake_encode()
    )
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in src.iterdir()}
    assert before == after


def test_temp_work_holds_one_image_at_a_time(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["A.CR3", "B.CR3", "C.CR3"])
    calls: list[Path] = []
    seen_alive: list[bool] = []
    inner = _fake_extract(calls)

    def extract(raw: Path, tmp: Path) -> Path | None:
        seen_alive.extend(prev.exists() for prev in calls)
        return inner(raw, tmp)  # type: ignore[no-any-return]

    cull_previews.make_previews(
        src, _out(tmp_path), 10**6, extract=extract, encode=_fake_encode()
    )
    assert len(calls) == 3
    assert not any(seen_alive)
    assert not any(p.exists() for p in calls)


# --- ambiguous names ---------------------------------------------------------


def test_case_collisions_are_all_skipped(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["IMG_1.CR3"])
    (src / "img_1.cr3").write_bytes(b"other")
    if len(list(src.iterdir())) != 2:
        pytest.skip("case-insensitive file system")
    (src / "IMG_2.CR3").write_bytes(b"x")
    out = _out(tmp_path)
    report = cull_previews.make_previews(
        src, out, 10**6, extract=_fake_extract(), encode=_fake_encode()
    )
    assert report.ambiguous == ["IMG_1.CR3", "img_1.cr3"]
    assert report.written == ["IMG_2.CR3"]
    assert [p.name for p in out.iterdir()] == ["IMG_2.CR3.jpg"]


def test_unicode_forms_count_as_ambiguous() -> None:
    composed = unicodedata.normalize("NFC", "Café.NEF")
    decomposed = unicodedata.normalize("NFD", "Café.NEF")
    usable, ambiguous = cull_previews.split_ambiguous(
        [composed, decomposed, "other.NEF"]
    )
    assert usable == ["other.NEF"]
    assert ambiguous == [composed, decomposed]


# --- missing and corrupt previews -------------------------------------------


def test_missing_and_corrupt_previews_are_counted_and_the_run_goes_on(
    tmp_path: Path,
) -> None:
    src = _shoot(tmp_path, ["a.CR3", "b.CR3", "c.CR3", "d.CR3"])
    good = _fake_extract()

    def extract(raw: Path, tmp: Path) -> Path | None:
        if raw.name == "a.CR3":
            return None
        if raw.name == "b.CR3":
            raise RuntimeError("exiftool timed out")
        return good(raw, tmp)  # type: ignore[no-any-return]

    def encode(embedded: Path, raw: Path) -> bytes:
        if raw.name == "c.CR3":
            raise OSError("cannot identify image file")
        return b"ok"

    out = _out(tmp_path)
    report = cull_previews.make_previews(
        src, out, 10**6, extract=extract, encode=encode
    )
    assert report.no_preview == ["a.CR3"]
    assert report.failed == ["b.CR3", "c.CR3"]
    assert report.written == ["d.CR3"]
    assert [p.name for p in out.iterdir()] == ["d.CR3.jpg"]


def test_existing_output_file_is_never_overwritten(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["a.CR3"])
    out = _out(tmp_path)
    (out / "a.CR3.jpg").write_bytes(b"mine")
    report = cull_previews.make_previews(
        src, out, 10**6, extract=_fake_extract(), encode=_fake_encode()
    )
    assert report.failed == ["a.CR3"]
    assert (out / "a.CR3.jpg").read_bytes() == b"mine"


def test_write_new_does_not_follow_a_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_bytes(b"keep")
    link = tmp_path / "link.jpg"
    link.symlink_to(target)
    with pytest.raises(OSError):
        cull_previews._write_new(link, b"new")
    assert target.read_bytes() == b"keep"


# --- budget -------------------------------------------------------------------


def test_budget_stops_before_an_oversized_write(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["a.CR3", "b.CR3", "c.CR3", "d.CR3"])
    calls: list[Path] = []
    out = _out(tmp_path)
    report = cull_previews.make_previews(
        src, out, 25, extract=_fake_extract(calls), encode=_fake_encode(10)
    )
    assert report.written == ["a.CR3", "b.CR3"]
    assert report.budget_skipped == ["c.CR3", "d.CR3"]
    assert report.bytes_written == 20
    assert sum(p.stat().st_size for p in out.iterdir()) <= 25
    assert len(calls) == 3  # d.CR3 is never extracted


def test_budget_exactly_full_is_allowed(tmp_path: Path) -> None:
    src = _shoot(tmp_path, ["a.CR3", "b.CR3"])
    report = cull_previews.make_previews(
        src, _out(tmp_path), 20, extract=_fake_extract(), encode=_fake_encode(10)
    )
    assert report.written == ["a.CR3", "b.CR3"]
    assert report.budget_skipped == []


# --- output folder ------------------------------------------------------------


def test_create_output_makes_a_new_folder(tmp_path: Path) -> None:
    src = _shoot(tmp_path, [])
    out = cull_previews.create_output(src, tmp_path / "new")
    assert out.is_dir()
    assert list(out.iterdir()) == []


@pytest.mark.parametrize("where", ["existing", "inside", "same", "deep", "no_parent"])
def test_create_output_refuses(tmp_path: Path, where: str) -> None:
    src = _shoot(tmp_path, [])
    (tmp_path / "existing").mkdir()
    (src / "sub").mkdir()
    target = {
        "existing": tmp_path / "existing",
        "inside": src / "new",
        "same": src,
        "deep": src / "sub" / "new",
        "no_parent": tmp_path / "missing" / "new",
    }[where]
    with pytest.raises(UsageError):
        cull_previews.create_output(src, target)
    assert not (src / "new").exists()
    assert not (src / "sub" / "new").exists()


def test_create_output_refuses_a_symlinked_way_into_the_source(tmp_path: Path) -> None:
    src = _shoot(tmp_path, [])
    door = tmp_path / "door"
    door.symlink_to(src)
    with pytest.raises(UsageError):
        cull_previews.create_output(src, door / "new")
    assert not (src / "new").exists()


@pytest.mark.parametrize("name", [".", "..", "x/.."])
def test_create_output_refuses_dot_names(tmp_path: Path, name: str) -> None:
    src = _shoot(tmp_path, [])
    with pytest.raises(UsageError):
        cull_previews.create_output(src, Path(name))


def test_check_source_refuses_a_file_and_a_missing_path(tmp_path: Path) -> None:
    f = tmp_path / "a.CR3"
    f.write_bytes(b"x")
    with pytest.raises(UsageError):
        cull_previews.check_source(f)
    with pytest.raises(UsageError):
        cull_previews.check_source(tmp_path / "nope")


# --- command line -------------------------------------------------------------


def _patch_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cull_previews, "_require_pillow", lambda: object())
    monkeypatch.setattr(
        "framedex.cull_previews.shutil.which", lambda _: "/usr/bin/exiftool"
    )
    monkeypatch.setattr(images, "_extract_raw_preview", _fake_extract())
    monkeypatch.setattr(cull_previews, "encode_preview", _fake_encode(1024))


def test_main_writes_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_tools(monkeypatch)
    src = _shoot(tmp_path, ["a.CR3", "b.CR3", "notes.txt"])
    out = tmp_path / "previews"
    code = cull_previews.main([str(src), "--output", str(out), "--max-mib", "1"])
    text = capsys.readouterr().out
    assert code == 0
    assert sorted(p.name for p in out.iterdir()) == ["a.CR3.jpg", "b.CR3.jpg"]
    assert "Wrote 2 previews" in text
    assert "Over the budget, skipped: 0" in text
    assert "1 other formats" in text
    assert "Attach previews" in text


def test_main_refuses_an_existing_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_tools(monkeypatch)
    src = _shoot(tmp_path, ["a.CR3"])
    out = _out(tmp_path)
    assert cull_previews.main([str(src), "--output", str(out)]) == 2
    assert list(out.iterdir()) == []
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize("budget", ["0", "-5"])
def test_main_refuses_a_bad_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    _patch_tools(monkeypatch)
    src = _shoot(tmp_path, ["a.CR3"])
    out = tmp_path / "previews"
    assert (
        cull_previews.main([str(src), "--output", str(out), "--max-mib", budget]) == 2
    )
    assert not out.exists()


def test_main_refuses_without_exiftool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_tools(monkeypatch)
    monkeypatch.setattr("framedex.cull_previews.shutil.which", lambda _: None)
    src = _shoot(tmp_path, ["a.CR3"])
    out = tmp_path / "previews"
    assert cull_previews.main([str(src), "--output", str(out)]) == 2
    assert not out.exists()


def test_report_escapes_control_characters(tmp_path: Path) -> None:
    report = Report(failed=["bad\nname.CR3"], budget_skipped=["z.CR3"])
    text = cull_previews.format_report(report, tmp_path, 256 * 1024 * 1024)
    assert "bad\\x0aname.CR3" in text
    assert "bad\nname" not in text
    assert "Over the budget, skipped: 1" in text
    assert "--max-mib" in text


# --- RAW orientation ------------------------------------------------------------


@pytest.mark.parametrize(
    ("stdout", "code", "expected"),
    [
        (b"6\n", 0, 6),
        (b"1\n", 0, 1),
        (b"", 0, None),
        (b"9\n", 0, None),
        (b"x", 0, None),
        (b"6", 1, None),
    ],
)
def test_raw_orientation_parses_exiftool(
    monkeypatch: pytest.MonkeyPatch, stdout: bytes, code: int, expected: int | None
) -> None:
    seen: list[list[str]] = []

    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(cmd)
        assert kwargs["stdin"] is subprocess.DEVNULL
        return subprocess.CompletedProcess(cmd, code, stdout, b"")

    monkeypatch.setattr("framedex.cull_previews.subprocess.run", run)
    assert cull_previews.raw_orientation(Path("/shoot/a.CR3")) == expected
    assert seen[0][:4] == ["exiftool", "-n", "-s3", "-Orientation"]


def test_raw_orientation_survives_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(cmd: list[str], **kwargs: Any) -> None:
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr("framedex.cull_previews.subprocess.run", run)
    assert cull_previews.raw_orientation(Path("/shoot/a.CR3")) is None


# --- real encoding, only when Pillow is installed -------------------------------


def _jpeg(tmp_path: Path, size: tuple[int, int], orientation: int | None) -> Path:
    Image = pytest.importorskip("PIL.Image")
    im = Image.new("RGB", size, (200, 30, 30))
    exif = Image.Exif()
    if orientation is not None:
        exif[cull_previews.EXIF_ORIENTATION_TAG] = orientation
    exif[0x010F] = "SyntheticCam"  # Make
    path = tmp_path / "embedded.jpg"
    im.save(
        path, "JPEG", exif=exif.tobytes(), icc_profile=b"synthetic-icc", comment=b"c"
    )
    return path


def _decode(data: bytes) -> Any:
    Image = pytest.importorskip("PIL.Image")
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def test_encode_uses_the_embedded_orientation(tmp_path: Path) -> None:
    embedded = _jpeg(tmp_path, (1200, 600), orientation=6)

    def never(raw: Path) -> int | None:
        raise AssertionError("RAW orientation must not be read")

    data = cull_previews.encode_preview(
        embedded, tmp_path / "a.CR3", read_orientation=never
    )
    im = _decode(data)
    assert im.format == "JPEG"
    assert im.size == (400, 800)
    assert len(im.getexif()) == 0
    assert "icc_profile" not in im.info
    assert "comment" not in im.info


def test_encode_falls_back_to_the_raw_orientation(tmp_path: Path) -> None:
    embedded = _jpeg(tmp_path, (1200, 600), orientation=None)
    data = cull_previews.encode_preview(
        embedded, tmp_path / "a.CR3", read_orientation=lambda _: 8
    )
    assert _decode(data).size == (400, 800)


def test_encode_keeps_landscape_and_small_images(tmp_path: Path) -> None:
    embedded = _jpeg(tmp_path, (300, 200), orientation=1)
    data = cull_previews.encode_preview(
        embedded, tmp_path / "a.CR3", read_orientation=lambda _: None
    )
    assert _decode(data).size == (300, 200)


def test_encode_refuses_corrupt_and_non_jpeg_data(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    corrupt = tmp_path / "corrupt.jpg"
    corrupt.write_bytes(b"\xff\xd8\xff not really a jpeg")
    with pytest.raises((OSError, SyntaxError, ValueError)):
        cull_previews.encode_preview(corrupt, tmp_path / "a.CR3", lambda _: None)
    png = tmp_path / "png.jpg"
    Image.new("RGB", (10, 10)).save(png, "PNG")
    with pytest.raises(ValueError):
        cull_previews.encode_preview(png, tmp_path / "a.CR3", lambda _: None)


def test_unwritable_names_fail_alone(tmp_path: Path) -> None:
    long_name = "a" * (255 - len(".CR3")) + ".CR3"
    src = _shoot(tmp_path, [long_name, "b.CR3"])
    out = _out(tmp_path)
    report = cull_previews.make_previews(
        src, out, 10**6, extract=_fake_extract(), encode=_fake_encode()
    )
    assert report.failed == [long_name]
    assert report.written == ["b.CR3"]
    assert os.listdir(out) == ["b.CR3.jpg"]
