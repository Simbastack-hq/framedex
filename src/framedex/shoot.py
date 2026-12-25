"""
framedex.shoot — one folder in, one offline review page out.

Experimental and unreleased. Run it from a source checkout:

    python -m framedex.shoot /chosen/shoot --output /new/folder

Open index.html in the new folder. It is the contact sheet with this shoot
already loaded: small upright previews, a suggested first pass and every other
photo one view away. The same suggestions and an equally long list of the
sharpest photos are frozen in lists.json for `framedex.cull_trial score`.

With --model NAME one vision model already running on this computer compares a few
previews on both sides of the cutoff, so it can change which photos are suggested,
see framedex.photo_vision.

Guarantees, in order of importance:
- originals are only read, never written, moved or renamed
- only regular files directly inside the named folder are read, never symlinks
- the output folder must be new and outside the source. index.html is written
  last, and a run that fails or is interrupted removes the folder it made
- every folder entry is on the sheet or listed with the reason it is not
- preview bytes stay under a budget
- no server, network or model is used without --model. With it, a run makes at
  most two requests to 127.0.0.1, and a failed one ends the run without a page
- ratings, sidecars and picks are never read, so the frozen lists are blind
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import shutil
import stat
import sys
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from framedex import cull, cull_previews, images, photo_rank, photo_vision
from framedex.cull_previews import PREVIEW_LONG_EDGE, PREVIEW_QUALITY, UsageError
from framedex.grouping import pair_raw_jpeg

STILL_EXTENSIONS = {".jpg", ".jpeg", ".png"}  # read directly, RAWs go via exiftool
SUGGESTED_SHARE = 0.2  # share of stacks in the first pass without --budget
MAX_ENTRIES = 100_000  # contact sheet limit on rows left off the sheet
MAX_REASON = 300  # longest ranking text shown on a card, in characters
MAX_LISTED = 20  # left-out names printed per reason, the page lists them all
TEMPLATE = Path(__file__).resolve().parents[2] / "tools" / "contact-sheet.html"
SLOT = '<script type="application/json" id="fdx-shoot"></script>'
CSP = "img-src blob: data:;"
# The generated page also draws its own previews. A page opened from disk has no
# origin that 'self' must match, so the file scheme is named as well.
PAGE_CSP = "img-src blob: data: 'self' file:;"

Ranking = Sequence[Mapping[str, Any]]  # rows of id, reason, sharpness, scene, vision


class ShootError(Exception):
    """The run started but could not produce a page."""


@dataclass(frozen=True)
class Frame:
    """One previewed file. `id` is opaque, `path` is the original."""

    id: str
    path: Path
    size: int
    preview: bytes
    sha256: str  # of the preview, so other pixels never share an identity

    @property
    def preview_name(self) -> str:
        # The hash keeps a page from drawing another run's previews.
        return f"{self.id}-{self.sha256[:12]}"


@dataclass(frozen=True)
class Result:
    index: Path
    stacks: int
    frames: int
    suggested: int
    gaps: list[dict[str, str]]
    compared: int = 0  # photos the local vision model looked at


def _frame_id(n: int) -> str:
    """Opaque id of the nth photo file in name order. Five digits, so ids sort
    like the names and break ties the same way in every list."""
    return f"f{n:05d}"


def scan(source: Path) -> tuple[list[str], list[dict[str, str]]]:
    """(photo names in name order, a gap row for every other folder entry)."""
    names: list[str] = []
    gaps: list[dict[str, str]] = []
    with os.scandir(source) as entries:
        for n, entry in enumerate(entries, 1):
            if n > MAX_ENTRIES:
                raise UsageError(f"the folder holds more than {MAX_ENTRIES:,} entries")
            if entry.is_symlink():
                reason = "symlink"
            elif not entry.is_file(follow_symlinks=False):
                reason = "not_a_regular_file"
            elif entry.name.startswith("."):
                reason = "hidden_file"
            elif (
                Path(entry.name).suffix.lower()
                not in STILL_EXTENSIONS | images.RAW_EXTENSIONS
            ):
                reason = "unsupported_format"
            elif "\\" in entry.name:  # the page would show only part of the name
                reason = "name_not_usable"
            else:
                names.append(entry.name)
                continue
            gaps.append({"id": str(source / entry.name), "reason": reason})
    if len(names) > cull.MAX_STACKS:
        raise UsageError(
            f"the folder holds more than {cull.MAX_STACKS:,} photos. Split the shoot"
        )
    return sorted(names), gaps


def encode_still(path: Path) -> bytes:
    """A small upright JPEG without metadata from a JPEG or PNG."""
    from PIL import Image, ImageOps

    # Cameras that append a second picture write a JPEG Pillow calls MPO. The
    # JPEG reader still opens it, on its first and full-size picture.
    with Image.open(path, formats=("JPEG", "PNG")) as opened:
        opened.draft("RGB", (PREVIEW_LONG_EDGE, PREVIEW_LONG_EDGE))
        im = (ImageOps.exif_transpose(opened) or opened).convert("RGB")
    im.thumbnail((PREVIEW_LONG_EDGE, PREVIEW_LONG_EDGE), Image.Resampling.LANCZOS)
    clean = Image.new("RGB", im.size)  # carries no EXIF, ICC, XMP or comments
    clean.paste(im)
    buf = io.BytesIO()
    clean.save(buf, "JPEG", quality=PREVIEW_QUALITY, optimize=True)
    return buf.getvalue()


def _preview(path: Path) -> bytes | None:
    """The preview of one photo, or None for a RAW without an embedded JPEG."""
    if path.suffix.lower() in STILL_EXTENSIONS:
        return encode_still(path)
    with tempfile.TemporaryDirectory(prefix="fdx-shoot-") as tmp:
        embedded = images._extract_raw_preview(path, Path(tmp))
        return cull_previews.encode_preview(embedded, path) if embedded else None


def make_previews(
    source: Path,
    names: list[str],
    folder: Path,
    max_bytes: int,
    gaps: list[dict[str, str]],
) -> list[Frame]:
    """Write a preview per photo into folder, in name order, and add a gap row
    for each one that failed. The first that does not fit the byte budget ends
    the previews, and it and every later photo become gaps."""
    frames: list[Frame] = []
    used = 0
    full = False
    for n, name in enumerate(names, 1):
        path = source / name
        reason, data, size = "preview_budget_full", None, 0
        if not full:
            reason = "preview_failed"
            try:
                info = os.lstat(path)  # again, in case the folder changed
                if stat.S_ISREG(info.st_mode):
                    size, data = info.st_size, _preview(path)
                    if data is None:
                        reason = "no_embedded_preview"
            except Exception:  # one bad file never ends the run
                data = None
            if data is not None and used + len(data) > max_bytes:
                reason, data, full = "preview_budget_full", None, True
        if data is None:
            gaps.append({"id": str(path), "reason": reason})
            continue
        sha = hashlib.sha256(data).hexdigest()
        frame = Frame(_frame_id(n), path, size, data, sha)
        cull_previews._write_new(folder / f"{frame.preview_name}.jpg", data)
        used += len(data)
        frames.append(frame)
    return frames


def check_ranking(rows: Ranking, ids: list[str]) -> list[dict[str, Any]]:
    """Plain copies of the ranking rows. Every id must appear exactly once, so
    no ranker or model can drop, repeat or invent a photo."""
    try:
        out = [
            {
                "id": r["id"],
                "reason": str(r["reason"])[:MAX_REASON],
                "sharpness": float(r["sharpness"]),
                "scene": str(r["scene"])[:MAX_REASON],
                "vision": r.get("vision"),
            }
            for r in rows
        ]
        complete = sorted(r["id"] for r in out) == sorted(ids)
    except (KeyError, TypeError, ValueError) as e:
        raise ShootError("the ranking returned a malformed row") from e
    if not complete:
        raise ShootError("the ranking did not return every photo exactly once")
    if not all(math.isfinite(r["sharpness"]) for r in out):
        raise ShootError("the ranking returned a sharpness that is not finite")
    return out


def _evidence(row: dict[str, Any]) -> list[str]:
    """The lines on a card. The page shows the first one without opening it."""
    if row["scene"].startswith(photo_rank.UNREADABLE):  # its sharpness is no score
        return ["Not scored, its preview is too small or unreadable. Never suggested"]
    lines = [
        row["reason"] or "No reason given",
        f"visual scene: {row['scene']}",
        f"sharpness: {row['sharpness']:.4g}",
    ]
    if seen := row["vision"]:
        lines.insert(0, f"Local model: {seen['note']}")
        lines.append(
            f"{seen['model'][:MAX_REASON]} compared {seen['compared']} photos, "
            f"this one was number {seen['baseline_rank']} before"
        )
    return lines


def freeze_lists(
    ranked: list[dict[str, Any]], budget: int, unseen: list[str]
) -> dict[str, Any]:
    """The `framedex-cull-trial-lists/1` document for these suggestions, under
    the ids of frames.json. `unseen` holds the stacks without any preview. They
    join the pool, so a pick among them counts as missed by both lists."""
    lists, key = photo_rank.freeze_trial(ranked, budget)
    for name in ("pool", "suggested", "sharpness"):
        lists[name] = [key[i] for i in lists[name]]
    if lists["suggested"] != [r["id"] for r in ranked[:budget]]:
        raise ShootError("the frozen list differs from the suggestions on the page")
    lists["pool"] = sorted([*lists["pool"], *unseen])
    return lists


def build_manifest(
    stacks: list[list[Frame]],
    ranked: list[dict[str, Any]],
    budget: int,
    gaps: list[dict[str, str]],
) -> dict[str, Any]:
    """An fdx-cull version 1 manifest. Stacks stay in name order, so All reads
    like the folder, and only `suggested` follows the ranking. The summary
    holds each preview's hash. Decisions bind to the manifest, so they never
    open on other photos that reuse the same names."""
    evidence = {r["id"]: r for r in ranked}
    photos = []
    for rank, stack in enumerate(stacks, 1):
        row = evidence[stack[0].id]
        photos.append(
            {
                "id": str(stack[0].path),
                "media_type": "image",
                "rating": None,
                "rating_source": "none",
                "creation_time": None,
                "scene": None,
                "group": {"kind": "raw_jpeg", "id": stack[0].id}
                if len(stack) > 1
                else None,
                "alternates": [str(f.path) for f in stack[1:]],
                "evidence": _evidence(row),
                "rank": rank,
            }
        )
    frames = [f for stack in stacks for f in stack]
    path_of = {f.id: str(f.path) for f in frames}
    return {
        "format": cull.FORMAT,
        "version": cull.VERSION,
        "input_records": len(frames) + len(gaps),
        "suggested": [path_of[r["id"]] for r in ranked[:budget]],
        "gaps": sorted(gaps, key=lambda g: (g["reason"], g["id"])),
        "sheet": {
            "photos": photos,
            "videos": [],
            "omitted": [],
            "summary": {
                "source": "framedex.shoot",
                "frames": [[str(f.path), f.size, f.sha256] for f in frames],
            },
        },
    }


def read_template(path: Path) -> str:
    try:
        page = path.read_text(encoding="utf-8")
    except OSError as e:
        raise UsageError(
            "tools/contact-sheet.html was not found. Run from a source checkout"
        ) from e
    if page.count(SLOT) != 1 or page.count(CSP) != 1:
        raise UsageError("tools/contact-sheet.html does not match this version")
    return page


def render_page(template: str, payload: dict[str, Any]) -> str:
    """The contact sheet with the shoot inside. The data is ASCII JSON without
    a single '<', so no file name can close the script block or add markup."""
    data = json.dumps(payload, allow_nan=False, separators=(",", ":"))
    slot = SLOT.replace("></", ">" + data.replace("<", "\\u003c") + "</")
    return template.replace(CSP, PAGE_CSP).replace(SLOT, slot)


def _write_json(path: Path, doc: dict[str, Any]) -> None:
    text = json.dumps(doc, allow_nan=False, indent=2) + "\n"
    cull_previews._write_new(path, text.encode("ascii"))


def _fill(
    source: Path,
    output: Path,
    names: list[str],
    gaps: list[dict[str, str]],
    budget: int | None,
    max_bytes: int,
    template: str,
    model: str | None,
    port: int,
) -> Result:
    folder = output / "previews"
    folder.mkdir()
    frames = make_previews(source, names, folder, max_bytes, gaps)
    if not frames:
        reasons = Counter(g["reason"] for g in gaps)
        raise ShootError(
            "no photo could be previewed: "
            + ", ".join(f"{k} {v}" for k, v in sorted(reasons.items()))
        )
    by_path = {f.path: f for f in frames}
    ids = {source / name: _frame_id(n) for n, name in enumerate(names, 1)}
    left_out = {g["id"]: g["reason"] for g in gaps}
    stacks: list[list[Frame]] = []
    unseen: list[str] = []
    rows: list[dict[str, Any]] = []  # the private map from ids to originals
    for unit in pair_raw_jpeg(list(ids)):
        stack = [by_path[p] for p in unit.files if p in by_path]
        lead = stack[0].id if stack else ids[unit.files[0]]
        if stack:
            stacks.append(stack)
        else:
            unseen.append(lead)
        for p in unit.files:
            row = {"id": ids[p], "stack": lead, "path": str(p)}
            if f := by_path.get(p):
                rows.append({**row, "bytes": f.size, "preview_sha256": f.sha256})
            else:
                rows.append({**row, "left_out": left_out[str(p)]})

    # A RAW + JPEG pair is one moment, so only its leader is ranked.
    previews = {stack[0].id: stack[0].preview for stack in stacks}
    count = budget or math.ceil(len(stacks) * SUGGESTED_SHARE)
    # The budget only words some reasons as "listed because the budget has room".
    # That could turn false once a model reorders, so it is then left at 1.
    ranked = check_ranking(
        photo_rank.rank(previews, count if model is None else 1), list(previews)
    )
    # An unscored preview is never suggested. It stays last and under All.
    scored = {
        r["id"]: previews[r["id"]]
        for r in ranked
        if not r["scene"].startswith(photo_rank.UNREADABLE)
    }
    count = min(count, len(scored))
    if model is not None:
        refined = photo_vision.refine(scored, ranked, count, model=model, port=port)
        ranked = check_ranking(refined, list(previews))

    manifest = build_manifest(stacks, ranked, count, gaps)
    _write_json(
        output / "ranking.json",
        {"format": "framedex-shoot-ranking/1", "budget": count, "ranked": ranked},
    )
    _write_json(
        output / "frames.json", {"format": "framedex-shoot-frames/1", "frames": rows}
    )
    if count:  # a trial needs at least one suggestion
        _write_json(output / "lists.json", freeze_lists(ranked, count, unseen))
    payload = {
        "name": source.name,
        "manifest": manifest,
        "previews": {str(f.path): f.preview_name for f in frames},
    }
    index = output / "index.html"
    cull_previews._write_new(index, render_page(template, payload).encode("utf-8"))
    compared = sum(r["vision"] is not None for r in ranked)
    return Result(index, len(stacks), len(frames), count, manifest["gaps"], compared)


def run(
    source: Path,
    output: Path,
    budget: int | None = None,
    max_mib: int = cull_previews.DEFAULT_MAX_MIB,
    model: str | None = None,
    port: int = photo_vision.PORT,
) -> Result:
    """Make the review folder. Raises UsageError before anything is written and
    ShootError, VisionError or OSError after removing the folder it made."""
    if max_mib < 1 or (budget is not None and budget < 1):
        raise UsageError("--max-mib and --budget must be at least 1")
    if model is not None:
        try:
            photo_vision.check_target(model, port)
        except photo_vision.VisionError as e:
            raise UsageError(str(e)) from e
    source = cull_previews.check_source(source)
    cull_previews._require_pillow()
    template = read_template(TEMPLATE)
    names, gaps = scan(source)
    if not names:
        raise UsageError("the folder holds no JPEG, PNG or supported RAW files")
    raws = sum(Path(n).suffix.lower() in images.RAW_EXTENSIONS for n in names)
    if raws and shutil.which("exiftool") is None:
        raise UsageError(f"exiftool is not on PATH, needed for {raws} RAW files")
    output = cull_previews.create_output(source, output)
    try:
        output.chmod(0o700)
        return _fill(
            source,
            output,
            names,
            gaps,
            budget,
            max_mib * 1024 * 1024,
            template,
            model,
            port,
        )
    except BaseException:  # Ctrl-C too. The folder is new and holds only our files
        shutil.rmtree(output, ignore_errors=True)
        raise


def format_result(result: Result) -> str:
    lines = [
        f"Open this page: {result.index.as_uri()}",
        f"{result.suggested} suggested of {result.stacks} "
        f"({result.frames} photo files, RAW + JPEG pairs stacked)",
        f"Not on the sheet: {len(result.gaps)}",
    ]
    if result.compared:
        lines.insert(2, f"The local model compared {result.compared} photos")
    by_reason: dict[str, list[str]] = {}
    for g in result.gaps:
        by_reason.setdefault(g["reason"], []).append(Path(g["id"]).name)
    for reason, names in by_reason.items():
        lines.append(f"  {reason.replace('_', ' ')}: {len(names)}")
        lines += [f"    {cull_previews._display(n)}" for n in names[:MAX_LISTED]]
        if len(names) > MAX_LISTED:
            lines.append(f"    and {len(names) - MAX_LISTED} more, listed on the page")
    if "preview_budget_full" in by_reason:
        lines.append("Raise --max-mib with a new output folder to include the rest.")
    lines.append("The folder holds private previews and paths. Keep it local.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m framedex.shoot",
        description="Experimental. Make an offline review page from one photo folder.",
    )
    parser.add_argument("source", type=Path, help="folder of photos (not recursive)")
    parser.add_argument(
        "--output", type=Path, required=True, help="new folder outside the source"
    )
    parser.add_argument(
        "--budget", type=int, help="stacks to suggest (default about 20%%)"
    )
    parser.add_argument(
        "--max-mib",
        type=int,
        default=cull_previews.DEFAULT_MAX_MIB,
        help="budget for all previews together, in MiB (default %(default)s)",
    )
    parser.add_argument(
        "--model",
        help="let this vision model, already served on 127.0.0.1, reorder up to "
        f"{photo_vision.MAX_FRAMES} photos around the cutoff. Off by default",
    )
    parser.add_argument(
        "--port",
        type=int,
        help=f"port of that server (default {photo_vision.PORT}), only with --model",
    )
    args = parser.parse_args(argv)
    try:
        if args.port is not None and args.model is None:
            raise UsageError("--port needs --model")
        port = photo_vision.PORT if args.port is None else args.port
        result = run(
            args.source, args.output, args.budget, args.max_mib, args.model, port
        )
    except UsageError as e:
        print(f"shoot: {e}", file=sys.stderr)
        return 2
    except (
        ShootError,
        photo_vision.VisionError,
        OSError,
        KeyboardInterrupt,
    ) as e:
        what = "interrupted" if isinstance(e, KeyboardInterrupt) else str(e)
        if isinstance(e, OSError):
            what = f"a file operation failed ({e.strerror})"
        left = os.path.lexists(args.output)
        kept = "A partial folder is left, delete it" if left else "Nothing was kept"
        if isinstance(e, photo_vision.VisionError):
            kept += ". Run again without --model for the ranking alone"
        print(f"shoot: {what}\n{kept}", file=sys.stderr)
        return 130 if isinstance(e, KeyboardInterrupt) else 1
    print(format_result(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
