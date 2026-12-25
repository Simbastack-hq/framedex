"""Tests for framedex.photo_rank. Every image is drawn here, none is a photo."""

from __future__ import annotations

import io
import random
from typing import Any

import pytest

from framedex import cull_trial
from framedex import photo_rank as pr

pytest.importorskip("PIL", reason="needs the images extra")
from PIL import Image, ImageChops, ImageDraw, ImageFilter

SIZE = (600, 400)


def jpeg(im: Image.Image, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def view(seed: int, subject_x: int | None = None) -> Image.Image:
    """A made-up place: random blocks. Optionally with a subject standing in it."""
    rng = random.Random(seed)
    im = Image.new("RGB", SIZE, tuple(rng.randrange(256) for _ in range(3)))
    draw = ImageDraw.Draw(im)
    for _ in range(40):
        x, y = rng.randrange(SIZE[0]), rng.randrange(SIZE[1])
        fill = tuple(rng.randrange(256) for _ in range(3))
        draw.rectangle((x, y, x + rng.randrange(30, 160), y + 90), fill=fill)
    if subject_x is not None:
        draw.ellipse((subject_x, 120, subject_x + 110, 380), fill=(240, 240, 235))
    return im


def soft(im: Image.Image, radius: float) -> Image.Image:
    return im.filter(ImageFilter.GaussianBlur(radius))


def order(ranked: list[dict[str, Any]]) -> list[str]:
    return [r["id"] for r in ranked]


@pytest.fixture(scope="module")
def shoot() -> dict[str, bytes]:
    """Five burst frames with a little handheld drift, one later moment in the
    same place, a softer second place and a damaged preview."""
    burst = view(1, subject_x=60)
    frames = {
        f"burst{i}": jpeg(soft(ImageChops.offset(burst, min(i, 3), 0), 0.2 * i))
        for i in range(5)
    }
    frames["moment"] = jpeg(soft(view(1, subject_x=380), 1.5))
    frames["elsewhere"] = jpeg(soft(view(2), 1.5))
    frames["broken"] = frames["burst0"][:400]
    return frames


def test_burst_yields_to_other_scene_and_distinct_moment(
    shoot: dict[str, bytes],
) -> None:
    ranked = pr.rank(shoot, 3)
    assert order(ranked)[:3] == ["burst0", "elsewhere", "moment"]
    assert sorted(order(ranked)) == sorted(shoot)
    by_id = {r["id"]: r for r in ranked}
    assert by_id["moment"]["scene"] == by_id["burst0"]["scene"]
    assert by_id["elsewhere"]["scene"] != by_id["burst0"]["scene"]
    # Variety is what puts them there: each is less sharp than a burst repeat.
    assert by_id["burst1"]["sharpness"] > by_id["moment"]["sharpness"]
    assert by_id["burst1"]["sharpness"] > by_id["elsewhere"]["sharpness"]
    for i in range(1, 5):
        assert "Near repeat" in by_id[f"burst{i}"]["reason"]


def test_order_ignores_input_order_and_budget(shoot: dict[str, bytes]) -> None:
    ranked = pr.rank(shoot, 3)
    assert pr.rank(dict(reversed(shoot.items())), 3) == ranked
    assert order(pr.rank(shoot, 100)) == order(ranked)


def test_identical_frames_tie_by_id() -> None:
    data = jpeg(view(3))
    ranked = pr.rank({"c": data, "a": data, "b": data}, 2)
    assert order(ranked) == ["a", "b", "c"]
    assert len({r["scene"] for r in ranked}) == 1
    assert "budget has room" in ranked[1]["reason"]
    assert "budget has room" not in ranked[2]["reason"]


def test_sharp_subject_on_soft_background_beats_evenly_soft_frame() -> None:
    im = soft(view(4), 6)
    im.paste(view(5).crop((0, 0, 200, 200)), (200, 100))
    ranked = pr.rank({"a-soft": jpeg(soft(view(6), 2)), "b-subject": jpeg(im)}, 1)
    assert order(ranked) == ["b-subject", "a-soft"]


def test_weak_unique_frame_waits_behind_distinct_moments() -> None:
    frames = {
        "place": jpeg(view(1, subject_x=60)),
        "moment": jpeg(view(1, subject_x=380)),
        "lenscap": jpeg(Image.new("RGB", SIZE, (3, 3, 3))),
    }
    ranked = pr.rank(frames, 2)
    assert order(ranked)[2] == "lenscap"
    assert "Little detail" in ranked[2]["reason"]


def test_damaged_previews_come_last_and_are_never_grouped() -> None:
    png = io.BytesIO()
    view(1).save(png, "PNG")
    good = jpeg(view(1))
    bad: dict[str, Any] = {
        "a-empty": b"",
        "b-noise": b"not a jpeg",
        "c-cut": good[: len(good) // 2],
        "d-png": png.getvalue(),
        "e-huge": jpeg(Image.new("RGB", (pr.MAX_EDGE + 1, 40))),
        "f-tiny": jpeg(Image.new("RGB", (8, 8))),
        "g-none": None,
    }
    ranked = pr.rank(bad | {"z-good": good}, 1)
    assert order(ranked) == ["z-good", *bad]
    assert all("could not be read" in r["reason"] for r in ranked[1:])
    assert all(r["sharpness"] == 0.0 for r in ranked[1:])
    assert len({r["scene"] for r in ranked}) == len(ranked)


@pytest.mark.parametrize("budget", [0, -1, True, 2.0, None])
def test_bad_budget_is_refused(budget: Any) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        pr.rank({}, budget)


def test_bad_ids_and_oversized_pools_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_key: Any = {7: b""}
    for previews in (bad_key, {"": b""}):
        with pytest.raises(ValueError, match="nonempty strings"):
            pr.rank(previews, 1)
    monkeypatch.setattr(pr, "MAX_FRAMES", 1)
    with pytest.raises(ValueError, match="at most 1 frames"):
        pr.rank({"a": b"", "b": b""}, 1)


def test_empty_pool() -> None:
    assert pr.rank({}, 5) == []


def test_frozen_trial_scores_actual_ranking_against_sharpness(
    shoot: dict[str, bytes],
) -> None:
    ranked = pr.rank(shoot, 3)
    lists, key = pr.freeze_trial(ranked, 3)
    assert [key[f] for f in lists["suggested"]] == order(ranked)[:3]
    by_sharpness = sorted(ranked, key=lambda r: (-r["sharpness"], r["id"]))
    assert [key[f] for f in lists["sharpness"]] == order(by_sharpness)[:3]
    # Pseudonyms follow frame ids, not rank, and cover the damaged frame too.
    assert [key[f] for f in lists["pool"]] == sorted(shoot)
    assert not any(ident in str(lists) for ident in shoot)

    # The existing scorer accepts the lists. Picks appear only at this step.
    alias = {ident: name for name, ident in key.items()}
    burst = [alias[f"burst{i}"] for i in range(5)]
    scenes = {
        "burst": {"frames": burst, "picks": burst[:1]},
        "moment": {"frames": [alias["moment"]], "picks": [alias["moment"]]},
        "other": {"frames": [alias["elsewhere"]], "picks": [alias["elsewhere"]]},
    }
    picks = {"format": cull_trial.PICKS_FORMAT, "scenes": scenes}
    report = cull_trial.score(lists, picks)
    assert report["suggested"]["scenes_covered"] == 3
    assert report["sharpness"]["scenes_covered"] == 1


def test_frozen_trial_refuses_unreadable_filler_and_repeated_ids(
    shoot: dict[str, bytes],
) -> None:
    ranked = pr.rank(shoot, 3)
    with pytest.raises(ValueError, match="7 readable frames"):
        pr.freeze_trial(ranked, 8)
    with pytest.raises(ValueError, match="repeats a frame id"):
        pr.freeze_trial([*ranked, ranked[0]], 3)
