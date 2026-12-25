"""Tests for framedex.shoot. Hermetic: synthetic pictures in tmp_path, exiftool
is replaced and no socket is opened. The ranking is a stand-in unless a test asks
for the real one."""

from __future__ import annotations

import base64
import io
import json
import random
from pathlib import Path
from typing import Any

import pytest

from framedex import cull_previews, cull_trial, darktable, images, photo_rank, shoot

Image = pytest.importorskip("PIL.Image")

ORIENTATION = cull_previews.EXIF_ORIENTATION_TAG
REAL_RANK = photo_rank.rank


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


def _no_connection(*_: Any, **__: Any) -> Any:
    raise AssertionError("a connection was opened without --model")


@pytest.fixture(autouse=True)
def _tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(photo_rank, "rank", _rank)
    monkeypatch.setattr("http.client.HTTPConnection", _no_connection)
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
    assert shoot.PAGE_CSP in result.index.read_text(encoding="utf-8")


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


def _view(path: Path, seed: int, size: tuple[int, int] = (240, 160)) -> Path:
    """A made-up place of random blocks, so the real ranking has detail to read."""
    rng = random.Random(seed)
    im = Image.new("RGB", size, tuple(rng.randrange(256) for _ in range(3)))
    for _ in range(30):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        color = tuple(rng.randrange(256) for _ in range(3))
        im.paste(color, (x, y, x + rng.randrange(8, 60), y + 30))
    im.save(path, "JPEG", quality=90)
    return path


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="ascii"))


@pytest.mark.parametrize("budget", [3, 99])
def test_the_frozen_lists_are_what_the_page_suggests_and_score(
    src: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    budget: int,
) -> None:
    monkeypatch.setattr(photo_rank, "rank", REAL_RANK)
    for n in range(4):
        _view(src / f"IMG_{n}.JPG", n)
    (src / "IMG_4.JPG").write_bytes((src / "IMG_0.JPG").read_bytes())  # a tie
    (src / "IMG_1.CR3").write_bytes(b"RAW" + (src / "IMG_1.JPG").read_bytes())
    (src / "IMG_2.CR3").write_bytes(b"RAW")  # only its JPEG can be shown
    (src / "IMG_8.JPG").write_bytes(b"\xff\xd8\xff broken")
    _view(src / "IMG_9.JPG", 9, (800, 8))  # shown, but too thin to score
    (src / "IMG_0.xmp").write_text("<xmp:Rating>5</xmp:Rating>")

    out = tmp_path / "out"
    assert shoot.main([str(src), "--output", str(out), "--budget", str(budget)]) == 0
    manifest = _payload(out / "index.html")["manifest"]
    lists = _load(out / "lists.json")
    frames = {f["id"]: f for f in _load(out / "frames.json")["frames"]}
    id_of = {Path(f["path"]).name: i for i, f in frames.items()}

    count = min(budget, 5)  # the thin photo and the broken one fill no place
    assert [frames[i]["path"] for i in lists["suggested"]] == manifest["suggested"]
    assert len(lists["suggested"]) == len(lists["sharpness"]) == count
    assert len(manifest["sheet"]["photos"]) == 6  # the thin photo is under All
    # Each moment is in the pool once: a pair under its lead, a failed photo too.
    assert {Path(frames[i]["path"]).name for i in lists["pool"]} == {
        "IMG_0.JPG",
        "IMG_1.CR3",
        "IMG_2.JPG",
        "IMG_3.JPG",
        "IMG_4.JPG",
        "IMG_8.JPG",
        "IMG_9.JPG",
    }
    assert frames[id_of["IMG_1.JPG"]]["stack"] == id_of["IMG_1.CR3"]
    assert frames[id_of["IMG_2.CR3"]]["stack"] == id_of["IMG_2.JPG"]
    assert frames[id_of["IMG_8.JPG"]]["left_out"] == "preview_failed"
    for name in ("lists.json", "ranking.json"):
        assert "IMG_" not in (out / name).read_text()

    # Picks arrive only now, through the unchanged scorer.
    picks = [lists["suggested"][0], id_of["IMG_8.JPG"]]
    scenes = {"s": {"frames": lists["pool"], "picks": picks}}
    doc = json.dumps({"format": cull_trial.PICKS_FORMAT, "scenes": scenes})
    monkeypatch.setattr("sys.stdin", io.StringIO(doc))
    capsys.readouterr()
    assert cull_trial.main(["score", str(out / "lists.json")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["budget"] == count
    assert report["suggested"]["hits"] == picks[:1]
    for arm in cull_trial.ARMS:
        assert id_of["IMG_8.JPG"] in report[arm]["missed_picks"]


def test_a_folder_without_a_scorable_photo_suggests_nothing(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(photo_rank, "rank", REAL_RANK)
    _view(src / "thin.jpg", 1, (800, 8))
    result = shoot.run(src, tmp_path / "out")
    manifest = _payload(result.index)["manifest"]
    darktable.check_manifest(manifest)
    assert (result.frames, manifest["suggested"]) == (1, [])
    (card,) = manifest["sheet"]["photos"]
    assert len(card["evidence"]) == 1  # no made-up scene or sharpness
    assert card["evidence"][0].startswith("Not scored")
    assert not (tmp_path / "out/lists.json").exists()


@pytest.mark.parametrize("scorable", [0, 1])
def test_a_model_is_refused_without_two_scored_photos(
    src: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scorable: int,
) -> None:
    monkeypatch.setattr(photo_rank, "rank", REAL_RANK)
    _view(src / "thin.jpg", 1, (800, 8))
    for n in range(scorable):
        _view(src / f"{n}.jpg", n)
    out = tmp_path / "out"  # the fixture fails the test if a connection opens
    assert shoot.main([str(src), "--output", str(out), "--model", "m"]) == 1
    assert "at least two readable previews" in capsys.readouterr().err
    assert not out.exists()


def test_a_frozen_list_that_differs_from_the_page_is_refused() -> None:
    rows = _rank({"f00001": b"", "f00002": b"", "f00003": b""}, 1)
    lists = shoot.freeze_lists(rows, 2, ["f00004"])
    assert lists["suggested"] == ["f00003", "f00002"]
    rows[0]["scene"] = f"{photo_rank.UNREADABLE}0001"  # the page would suggest it
    with pytest.raises(shoot.ShootError, match="differs"):
        shoot.freeze_lists(rows, 2, [])


class _Server:
    """Answers every request with the labels in reverse order, or fails."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Any, ...]] = []

    def __call__(self, host: str, port: int, timeout: float) -> Any:
        server = self

        class Connection:
            def request(
                self, method: str, path: str, body: bytes, headers: Any
            ) -> None:
                server.calls.append((host, port, path, headers, json.loads(body)))
                if server.error:
                    raise server.error

            def getresponse(self) -> Any:
                count = len(_sent(server.calls[-1]))
                ranking = [
                    {"image": n, "why": f"note {n}"} for n in range(count, 0, -1)
                ]
                message = {"content": json.dumps({"ranking": ranking})}
                choice = {"finish_reason": "stop", "message": message}
                reply = {"model": "local-vision", "choices": [choice]}
                stream = io.BytesIO(json.dumps(reply).encode())
                stream.status = 200  # type: ignore[attr-defined]
                return stream

            def close(self) -> None:
                pass

        return Connection()


def _sent(call: tuple[Any, ...]) -> list[bytes]:
    parts = call[4]["messages"][0]["content"]
    urls = [p["image_url"]["url"] for p in parts if p["type"] == "image_url"]
    return [base64.b64decode(u.split(",", 1)[1]) for u in urls]


def test_a_named_local_model_changes_the_page_and_the_frozen_list(
    src: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(photo_rank, "rank", REAL_RANK)
    for n in range(10):
        _view(src / f"SECRET_{n}.JPG", n)
    _view(src / "SECRET_thin.JPG", 99, (800, 8))
    plain = tmp_path / "plain"
    assert shoot.main([str(src), "--output", str(plain), "--budget", "7"]) == 0

    server = _Server()
    monkeypatch.setattr("http.client.HTTPConnection", server)
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "HF_TOKEN"):
        monkeypatch.setenv(name, "SECRET-key")
    for name in ("http_proxy", "HTTP_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://SECRET-proxy:1")
    out = tmp_path / "out"
    args = [str(src), "--output", str(out), "--budget", "7", "--model", "local-vision"]
    capsys.readouterr()
    assert shoot.main(args) == 0
    assert "The local model compared 8 photos" in capsys.readouterr().out

    # Two requests, the same eight stripped previews, and nothing about them.
    # They are numbers 3 to 10. The thin photo is number 11 and never sent.
    assert len(server.calls) == 2
    before = [r["id"] for r in _load(plain / "ranking.json")["ranked"]]
    frames = {f["id"]: f for f in _load(out / "frames.json")["frames"]}
    previews = _payload(out / "index.html")["previews"]
    shown = [
        (out / "previews" / f"{previews[frames[i]['path']]}.jpg").read_bytes()
        for i in before[2:10]
    ]
    for call in server.calls:
        assert call[:4] == (
            "127.0.0.1",
            8077,
            "/v1/chat/completions",
            {"Content-Type": "application/json"},
        )
        assert _sent(call) == shown
        text = json.dumps(call[4])
        for private in ("SECRET", str(tmp_path), "f000", "scene-", "sharpness"):
            assert private not in text

    # Numbers 8 to 10 came in from below the cutoff. The page and the frozen
    # list agree.
    lists = _load(out / "lists.json")
    assert lists["suggested"] == [*before[:2], *before[9:4:-1]]
    assert lists["sharpness"] == _load(plain / "lists.json")["sharpness"]
    manifest = _payload(out / "index.html")["manifest"]
    assert [frames[i]["path"] for i in lists["suggested"]] == manifest["suggested"]
    photos = {p["id"]: p for p in manifest["sheet"]["photos"]}
    assert len(photos) == 11
    promoted = photos[manifest["suggested"][2]]["evidence"]
    assert promoted[0] == "Local model: note 8"
    assert (
        promoted[-1] == "local-vision compared 8 photos, this one was number 10 before"
    )
    for i in (before[0], before[10]):
        untouched = photos[frames[i]["path"]]["evidence"]
        assert not any("model" in line for line in untouched)


def test_a_failed_model_leaves_no_page(
    src: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for n in range(2):
        _picture(src / f"{n}.jpg")
    out = tmp_path / "out"
    base = [str(src), "--output", str(out)]
    # A bad request is refused before any preview is made or server contacted.
    for bad in (["--model", " "], ["--model", "m", "--port", "0"], ["--port", "8077"]):
        assert shoot.main([*base, *bad]) == 2
    server = _Server(ConnectionRefusedError())
    monkeypatch.setattr("http.client.HTTPConnection", server)
    capsys.readouterr()
    assert shoot.main([*base, "--model", "local-vision"]) == 1
    said = capsys.readouterr()
    assert (said.out, len(server.calls)) == ("", 1)
    assert "first pass" in said.err
    assert "without --model" in said.err
    assert not out.exists()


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
    assert not out.exists()
    assert [p.name for p in src.iterdir()] == ["a.CR3"]
