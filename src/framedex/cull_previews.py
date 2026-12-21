"""
framedex.cull_previews — opt-in local JPEG previews of RAW files for review.

Experimental and unreleased. The contact sheet never opens a path from a
manifest, so a RAW frame stays offline until the person attaches a picture
of it. This helper makes those pictures from one folder the person names:

    python -m framedex.cull_previews /chosen/shoot --output /new/folder

For each supported RAW directly inside the folder it pulls the embedded JPEG
with exiftool (the same extraction the indexer uses), turns it upright, shrinks
it to at most 800 px on the long edge and writes a new metadata-free JPEG named
NAME.CR3.jpg into a new output folder outside the source.

Guarantees, in order of importance:
- originals are only read, never written, moved or renamed
- only the named folder is read, not recursively, and only regular RAW files
  (symlinks are skipped, nothing comes from a manifest)
- the output folder must be new and outside the source, files are created
  exclusively so nothing is ever overwritten
- total preview bytes stay under a budget (default 256 MiB), temporary work
  holds one image at a time and is deleted straight after
- no network access, no model calls
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from framedex import images
from framedex.pipeline import EXIFTOOL_TIMEOUT_SEC

PREVIEW_LONG_EDGE = 800  # longest side of a written preview, in pixels
PREVIEW_QUALITY = 82  # JPEG quality of a written preview
DEFAULT_MAX_MIB = 256  # default budget for all previews of one run together
PREVIEW_SUFFIX = ".jpg"  # appended to the full RAW name, e.g. IMG_1.CR3.jpg
EXIF_ORIENTATION_TAG = 0x0112  # standard EXIF Orientation tag id

Extractor = Callable[[Path, Path], "Path | None"]  # (raw, temp dir) -> JPEG or None
Encoder = Callable[[Path, Path], bytes]


class UsageError(Exception):
    """The run was refused before any preview was made."""


@dataclass
class Report:
    """What one run did. Names are bare file names inside the source folder."""

    written: list[str] = field(default_factory=list)
    bytes_written: int = 0
    no_preview: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    budget_skipped: list[str] = field(default_factory=list)
    symlinks: int = 0
    not_regular: int = 0
    hidden: int = 0
    not_raw: int = 0


# ---------------------------------------------------------------------------
# Folder checks
# ---------------------------------------------------------------------------


def check_source(source: Path) -> Path:
    """The source must be an existing folder. Returns it resolved."""
    try:
        resolved = source.resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise UsageError("the source folder does not exist or cannot be read") from e
    if not resolved.is_dir():
        raise UsageError("the source is not a folder")
    return resolved


def create_output(source: Path, output: Path) -> Path:
    """Create the new output folder. Refuses an existing path, a missing parent
    and any place inside the source (checked by file identity, so a different
    spelling or a symlinked parent cannot sneak it in)."""
    if output.name in ("", ".", ".."):
        raise UsageError("the output must name a new folder")
    try:
        parent = output.parent.resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise UsageError("the parent of the output folder must already exist") from e
    target = parent / output.name
    if os.path.lexists(target):
        raise UsageError("the output already exists. Choose a new folder")
    for ancestor in (parent, *parent.parents):
        try:
            if os.path.samefile(ancestor, source):
                raise UsageError("the output folder must be outside the source folder")
        except OSError:
            continue
    try:
        target.mkdir()
    except FileExistsError as e:
        raise UsageError("the output already exists. Choose a new folder") from e
    except OSError as e:
        raise UsageError("the output folder could not be created") from e
    return target


def scan_source(source: Path, report: Report) -> list[str]:
    """Names of regular RAW files directly inside source, sorted. Symlinks,
    folders, special files, hidden files and other formats are counted and
    skipped. Nothing below the folder is read."""
    names: list[str] = []
    with os.scandir(source) as entries:
        for entry in entries:
            if entry.is_symlink():
                report.symlinks += 1
            elif not entry.is_file(follow_symlinks=False):
                report.not_regular += 1
            elif entry.name.startswith("."):
                report.hidden += 1
            elif Path(entry.name).suffix.lower() not in images.RAW_EXTENSIONS:
                report.not_raw += 1
            else:
                names.append(entry.name)
    return sorted(names)


def _name_key(name: str) -> str:
    """Two names that a case-insensitive or normalizing file system or a
    person could confuse share a key."""
    return unicodedata.normalize("NFC", name).casefold()


def split_ambiguous(names: list[str]) -> tuple[list[str], list[str]]:
    """Split names into (usable, ambiguous). Every name whose preview name
    could collide with another one, ignoring case and Unicode form, is
    ambiguous, and so are all its partners."""
    counts: dict[str, int] = {}
    for name in names:
        key = _name_key(name)
        counts[key] = counts.get(key, 0) + 1
    usable = [n for n in names if counts[_name_key(n)] == 1]
    ambiguous = [n for n in names if counts[_name_key(n)] > 1]
    return usable, ambiguous


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------


def raw_orientation(raw: Path) -> int | None:
    """EXIF Orientation of the RAW itself, read with exiftool. None when it is
    missing, unreadable or out of range."""
    try:
        result = subprocess.run(
            ["exiftool", "-n", "-s3", "-Orientation", str(raw)],
            capture_output=True,
            timeout=EXIFTOOL_TIMEOUT_SEC,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.decode("ascii", "replace").strip().splitlines()
    try:
        value = int(text[0]) if text else 0
    except ValueError:
        return None
    return value if 1 <= value <= 8 else None


def _require_pillow() -> Any:
    try:
        from PIL import Image
    except ImportError as e:  # pragma: no cover - exercised via the [images] extra
        raise UsageError(
            "previews need the 'images' extra. "
            "Install with: uv pip install -e '.[images]'"
        ) from e
    return Image


def encode_preview(
    embedded: Path,
    raw: Path,
    read_orientation: Callable[[Path], int | None] = raw_orientation,
) -> bytes:
    """Re-encode an embedded JPEG as a small upright JPEG with no metadata.

    The embedded JPEG's own Orientation wins when it says to turn or flip.
    Otherwise the RAW's Orientation is used, because most cameras record the
    turn only on the RAW. Raises on anything Pillow cannot decode."""
    Image = _require_pillow()
    transposes = {
        2: Image.Transpose.FLIP_LEFT_RIGHT,
        3: Image.Transpose.ROTATE_180,
        4: Image.Transpose.FLIP_TOP_BOTTOM,
        5: Image.Transpose.TRANSPOSE,
        6: Image.Transpose.ROTATE_270,
        7: Image.Transpose.TRANSVERSE,
        8: Image.Transpose.ROTATE_90,
    }
    with Image.open(embedded) as opened:
        if opened.format != "JPEG":
            raise ValueError("the embedded preview is not a JPEG")
        orientation = opened.getexif().get(EXIF_ORIENTATION_TAG)
        if orientation not in transposes:
            orientation = read_orientation(raw)
        opened.draft("RGB", (PREVIEW_LONG_EDGE, PREVIEW_LONG_EDGE))
        im = opened.convert("RGB")
    im.thumbnail((PREVIEW_LONG_EDGE, PREVIEW_LONG_EDGE), Image.Resampling.LANCZOS)
    if orientation in transposes:
        im = im.transpose(transposes[orientation])
    # A fresh image carries no EXIF, ICC, XMP or comments from the source.
    clean = Image.new("RGB", im.size)
    clean.paste(im)
    buf = io.BytesIO()
    clean.save(buf, "JPEG", quality=PREVIEW_QUALITY, optimize=True)
    return buf.getvalue()


def _write_new(path: Path, data: bytes) -> None:
    """Create path exclusively and write data. Never follows or replaces an
    existing entry. Removes the partial file if the write is interrupted."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o644)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def make_previews(
    source: Path,
    output: Path,
    max_bytes: int,
    extract: Extractor | None = None,
    encode: Encoder | None = None,
) -> Report:
    """Write previews for the RAW files directly inside source into output,
    which must already exist and be empty (see create_output). Files are
    handled in name order. Once one preview does not fit the budget, it and
    every later file are skipped and counted, so no extraction is wasted."""
    extract = extract or images._extract_raw_preview
    encode = encode or encode_preview
    report = Report()
    usable, report.ambiguous = split_ambiguous(scan_source(source, report))
    budget_full = False
    for name in usable:
        if budget_full:
            report.budget_skipped.append(name)
            continue
        raw = source / name
        try:
            # Re-check right before reading, in case the folder changed.
            if not stat.S_ISREG(os.lstat(raw).st_mode):
                report.failed.append(name)
                continue
            with tempfile.TemporaryDirectory(prefix="fdx-cull-preview-") as tmp:
                embedded = extract(raw, Path(tmp))
                data = encode(embedded, raw) if embedded is not None else None
        except Exception:
            report.failed.append(name)
            continue
        if data is None:
            report.no_preview.append(name)
            continue
        if report.bytes_written + len(data) > max_bytes:
            budget_full = True
            report.budget_skipped.append(name)
            continue
        try:
            _write_new(output / (name + PREVIEW_SUFFIX), data)
        except OSError:
            report.failed.append(name)
            continue
        report.written.append(name)
        report.bytes_written += len(data)
    return report


def _display(name: str) -> str:
    """A file name safe to print. Control and undecodable characters are
    shown as escapes."""
    return "".join(
        ch
        if ch.isprintable() and not 0xD800 <= ord(ch) <= 0xDFFF
        else f"\\x{ord(ch):02x}"
        for ch in name
    )


def format_report(report: Report, output: Path, max_bytes: int) -> str:
    mib = 1024 * 1024
    lines = [
        f"Wrote {len(report.written)} previews "
        f"({report.bytes_written / mib:.1f} of {max_bytes / mib:.0f} MiB) to {_display(str(output))}",
        f"No embedded preview: {len(report.no_preview)}",
        f"Failed or unreadable: {len(report.failed)}",
        f"Ambiguous names, skipped: {len(report.ambiguous)}",
        f"Over the budget, skipped: {len(report.budget_skipped)}",
        f"Not read: {report.symlinks} symlinks, {report.not_regular} folders or "
        f"special files, {report.hidden} hidden files, {report.not_raw} other formats",
    ]
    for label, names in (
        ("No embedded preview", report.no_preview),
        ("Failed", report.failed),
        ("Ambiguous", report.ambiguous),
    ):
        for name in names:
            lines.append(f"  {label}: {_display(name)}")
    if report.budget_skipped:
        lines.append(
            f"  First skipped for budget: {_display(report.budget_skipped[0])}. "
            "Raise --max-mib in a new output folder to include the rest."
        )
    lines += [
        "",
        "Next: open tools/contact-sheet.html, load your shoot.json, then choose",
        "Attach previews and pick the .jpg files in the output folder.",
        "Previews are disposable. Delete the folder when you are done.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m framedex.cull_previews",
        description=(
            "Experimental. Write small upright JPEG previews of the RAW files "
            "directly inside one folder into a new folder, for the contact sheet."
        ),
    )
    parser.add_argument("source", type=Path, help="folder of RAW files (not recursive)")
    parser.add_argument(
        "--output", type=Path, required=True, help="new folder outside the source"
    )
    parser.add_argument(
        "--max-mib",
        type=int,
        default=DEFAULT_MAX_MIB,
        help=f"budget for all previews together, in MiB (default {DEFAULT_MAX_MIB})",
    )
    args = parser.parse_args(argv)
    try:
        if args.max_mib < 1:
            raise UsageError("--max-mib must be at least 1")
        source = check_source(args.source)
        _require_pillow()
        if shutil.which("exiftool") is None:
            raise UsageError("exiftool is not on PATH")
        output = create_output(source, args.output)
    except UsageError as e:
        print(f"cull_previews: {e}", file=sys.stderr)
        return 2
    max_bytes = args.max_mib * 1024 * 1024
    try:
        report = make_previews(source, output, max_bytes)
    except OSError:
        print("cull_previews: the source folder could not be listed", file=sys.stderr)
        return 1
    print(format_report(report, output, max_bytes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
