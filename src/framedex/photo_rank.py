"""
photo_rank.py — Order review previews by technical evidence and visual variety.

Pure functions over preview bytes: no paths, network, model calls or editor
labels. `rank` returns every frame it was given, so nothing is ever dropped.
The order is a starting point for a person, not a judgement of taste.

How the order is made (docs/photo-rank.md has the plain version):
1. Measure each preview: detail in its most detailed areas, less a penalty for
   heavy clipping. Also a small layout and colour signature.
2. Walk the frames from the strongest down. A frame that looks almost the same
   as a stronger one is a near repeat. One that looks related is a distinct
   moment in the same scene. Anything else starts a new scene.
3. List each scene's strongest frame, then further distinct moments scene by
   scene, then unusually weak frames, then near repeats, then unreadable ones.

Experimental and unreleased. Needs the `images` extra (Pillow).
"""

from __future__ import annotations

import io
import statistics
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from framedex.cull_previews import _require_pillow
from framedex.cull_trial import LISTS_FORMAT

MAX_FRAMES = 12_000  # same as the contact sheet limit; comparisons are quadratic
MAX_EDGE = 2048  # a larger preview is refused before its pixels are decoded
WORK_EDGE = 512  # long edge every measurement is made at
MIN_EDGE = 16  # shortest working side that can still be measured
TILES = 4  # detail is measured on a TILES x TILES grid, top quarter counts
CLIP_FREE = 0.25  # share of pure black or white pixels that costs nothing
WEAK_SHARE = 0.1  # below this share of the shoot's median score a frame is weak
EDGE_GRID = 16  # layout signature: EDGE_GRID x EDGE_GRID left-right steps
EDGE_STEP = 6  # brightness step (0-255) below which neighbouring cells are equal
COLOUR_GRID = 4  # colour signature: COLOUR_GRID x COLOUR_GRID RGB cells
# Signature distances, in differing bits (at most 512 layout, 336 colour). Set
# on synthetic images only, not tuned on a real shoot.
REPEAT_EDGE, REPEAT_COLOUR = 40, 24  # both at most: near repeat
SCENE_EDGE, SCENE_COLOUR = 120, 56  # both at most: same scene
UNREADABLE = "unreadable-"  # scene prefix of a frame that was never compared

_MOMENT, _WEAK, _REPEAT = range(3)  # list order of readable frames


@dataclass(frozen=True)
class _Measure:
    sharpness: float  # variance of the Laplacian over the whole frame
    quality: float  # what the order uses
    edges: int  # layout signature
    colour: int  # colour signature


def _measure(data: bytes) -> _Measure:
    """Measure one preview. Raises on anything that is not a bounded JPEG."""
    Image = _require_pillow()
    from PIL import ImageFilter, ImageStat

    with Image.open(io.BytesIO(data), formats=("JPEG",)) as opened:
        if max(opened.size) > MAX_EDGE:
            raise ValueError("preview is too large")
        rgb = opened.convert("RGB")
    rgb.thumbnail((WORK_EDGE, WORK_EDGE))
    if min(rgb.size) < MIN_EDGE:
        raise ValueError("preview is too small")
    grey = rgb.convert("L")

    # Offset 128 keeps negative responses. Pillow copies the border unfiltered,
    # so it is cropped away.
    kernel = ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), 1, 128)
    detail = grey.filter(kernel).crop((1, 1, grey.width - 1, grey.height - 1))
    w, h = detail.size
    tiles = sorted(
        ImageStat.Stat(
            detail.crop(
                (
                    x * w // TILES,
                    y * h // TILES,
                    (x + 1) * w // TILES,
                    (y + 1) * h // TILES,
                )
            )
        ).var[0]
        for y in range(TILES)
        for x in range(TILES)
    )
    # The most detailed quarter, so a soft background does not count against a
    # sharp subject.
    focus = statistics.fmean(tiles[-(TILES * TILES // 4) :])
    hist = grey.histogram()
    clipped = (sum(hist[:3]) + sum(hist[-3:])) / sum(hist)

    box = Image.Resampling.BOX
    cells = grey.resize((EDGE_GRID + 1, EDGE_GRID), box).tobytes()
    edges = 0
    for i in range(len(cells)):
        if i % (EDGE_GRID + 1) != EDGE_GRID:  # the last cell has no neighbour
            step = cells[i + 1] - cells[i]
            edges = edges << 2 | (step > EDGE_STEP) | (step < -EDGE_STEP) << 1
    # Eight levels written as runs of ones, so counting differing bits adds up
    # the level differences.
    colour = 0
    for value in rgb.resize((COLOUR_GRID, COLOUR_GRID), box).tobytes():
        colour = colour << 7 | (1 << (value >> 5)) - 1
    return _Measure(
        sharpness=round(ImageStat.Stat(detail).var[0], 2),
        quality=focus * (1 - max(0.0, clipped - CLIP_FREE)),
        edges=edges,
        colour=colour,
    )


@dataclass
class _Placed:
    id: str
    measure: _Measure
    scene: int
    tier: int
    turn: int  # how many frames of this tier the scene placed earlier


def _place(measures: Mapping[str, _Measure]) -> list[_Placed]:
    """Group the frames and return them in final order. Each frame is compared
    with stronger, non-repeat frames only, so the work is at most n * n / 2
    integer comparisons however the shoot looks."""
    if not measures:
        return []
    floor = WEAK_SHARE * statistics.median(m.quality for m in measures.values())
    kept: list[tuple[int, int, int, bool]] = []  # edges, colour, scene, opens scene
    turns: Counter[tuple[int, int]] = Counter()
    scenes = 0
    placed: list[_Placed] = []
    for ident in sorted(measures, key=lambda i: (-measures[i].quality, i)):
        m = measures[ident]
        repeat: tuple[int, int] | None = None  # (distance, scene), nearest
        related: tuple[int, int] | None = None
        for edges, colour, scene, opens in kept:
            de = (m.edges ^ edges).bit_count()
            if de > SCENE_EDGE:
                continue
            dc = (m.colour ^ colour).bit_count()
            if dc > SCENE_COLOUR:
                continue
            found = (de + dc, scene)
            if de <= REPEAT_EDGE and dc <= REPEAT_COLOUR:
                repeat = min(repeat or found, found)
            # Only a scene's first frame admits new moments, so a slow pan
            # cannot chain unrelated views into one scene.
            elif opens:
                related = min(related or found, found)
        if repeat:
            scene, tier = repeat[1], _REPEAT
        else:
            scene = related[1] if related else scenes
            scenes += related is None
            kept.append((m.edges, m.colour, scene, related is None))
            tier = _WEAK if m.quality < floor else _MOMENT
        placed.append(_Placed(ident, m, scene, tier, turns[scene, tier]))
        turns[scene, tier] += 1
    placed.sort(key=lambda p: (p.tier, p.turn, -p.measure.quality, p.id))
    return placed


def _reason(p: _Placed, scene_size: int, in_budget: bool) -> str:
    if p.tier == _MOMENT:
        if p.turn:
            return "Distinct moment in a scene that already has a stronger frame"
        if scene_size == 1:
            return "Only frame of its scene"
        return f"Strongest technical score of {scene_size} frames in its scene"
    text = (
        "Near repeat of a stronger frame"
        if p.tier == _REPEAT
        else "Little detail or heavy clipping compared with the rest of the shoot"
    )
    return text + (", listed because the budget has room" if in_budget else "")


def _check_budget(budget: Any) -> None:
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("budget must be a positive integer")


def rank(previews: dict[str, bytes], budget: int) -> list[dict[str, Any]]:
    """Every id exactly once, strongest and most varied first.

    `previews` maps opaque frame ids to upright JPEG previews. Each result has
    `id`, `reason`, `sharpness` and `scene`. The first `budget` results are the
    suggested first pass. The budget changes only the wording of reasons, never
    the order, and neither does the order of the input. A preview that cannot
    be read comes last with sharpness 0.0 and a scene of its own.

    Raises ValueError on a bad budget, a non-string or empty id, or more than
    MAX_FRAMES frames, and UsageError when Pillow is not installed."""
    _check_budget(budget)
    if len(previews) > MAX_FRAMES:
        raise ValueError(f"at most {MAX_FRAMES} frames can be ranked at once")
    if not all(isinstance(i, str) and i for i in previews):
        raise ValueError("frame ids must be nonempty strings")
    _require_pillow()

    measures: dict[str, _Measure] = {}
    unreadable: list[str] = []
    for ident in sorted(previews):
        try:
            measures[ident] = _measure(previews[ident])
        except Exception:  # Pillow raises many types on damaged data
            unreadable.append(ident)

    placed = _place(measures)
    sizes = Counter(p.scene for p in placed)
    names: dict[int, str] = {}  # scenes are numbered in the order they appear
    out: list[dict[str, Any]] = []
    for position, p in enumerate(placed):
        out.append(
            {
                "id": p.id,
                "reason": _reason(p, sizes[p.scene], position < budget),
                "sharpness": p.measure.sharpness,
                "scene": names.setdefault(p.scene, f"scene-{len(names) + 1:04d}"),
            }
        )
    for n, ident in enumerate(unreadable, 1):
        out.append(
            {
                "id": ident,
                "reason": "Preview could not be read, so it was not scored or compared",
                "sharpness": 0.0,
                "scene": f"{UNREADABLE}{n:04d}",
            }
        )
    return out


def freeze_trial(
    ranked: Iterable[Mapping[str, Any]], budget: int
) -> tuple[dict[str, Any], dict[str, str]]:
    """Freeze this ranking against plain sharpness for `cull_trial score`.

    `ranked` is the output of `rank`. Returns `(lists, key)`: `lists` follows
    the `framedex-cull-trial-lists/1` format and holds pseudonyms only, `key`
    maps each pseudonym to its frame id and must stay out of the trial files.
    Pseudonyms follow sorted frame ids, so they say nothing about the ranking.
    Only `id`, `sharpness` and `scene` are read. Unreadable frames stay in the
    pool but are never listed. Raises ValueError when there are fewer readable
    frames than `budget`, or an id repeats."""
    _check_budget(budget)
    rows = list(ranked)
    alias = {i: f"f{n:05d}" for n, i in enumerate(sorted(r["id"] for r in rows), 1)}
    if len(alias) != len(rows):
        raise ValueError("ranked repeats a frame id")
    readable = [r for r in rows if not r["scene"].startswith(UNREADABLE)]
    if budget > len(readable):
        raise ValueError(f"budget is larger than the {len(readable)} readable frames")
    sharpest = sorted(readable, key=lambda r: (-r["sharpness"], r["id"]))
    lists = {
        "format": LISTS_FORMAT,
        "budget": budget,
        "pool": sorted(alias.values()),
        "suggested": [alias[r["id"]] for r in readable[:budget]],
        "sharpness": [alias[r["id"]] for r in sharpest[:budget]],
    }
    return lists, {name: ident for ident, name in alias.items()}
