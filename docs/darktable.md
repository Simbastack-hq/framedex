# Verified picks for darktable

Experimental and unreleased. Run it from source. The formats may change. Design: [2026-12-21-darktable.md](superpowers/specs/2026-12-21-darktable.md).

`python -m framedex.darktable` takes the RAW frames you picked on the [contact sheet](contact-sheet.md) and, only when you ask, copies exactly those files into a new folder for a first darktable import. Every file is matched by its exact name in one folder you name and by a SHA-256 of its bytes, never by a similar name, a timestamp or a volume label.

It does not render, edit or open darktable. It uses no network and no model, and it adds no dependencies.

## Usage

```sh
# 1. Before review: bind the manifest to the one folder holding the RAW files.
python -m framedex.darktable bind shoot.json --source /Volumes/SSD-2024/2024-08-shoot --out shoot.bound.json

# 2. Open shoot.bound.json (not shoot.json) in tools/contact-sheet.html, pick, then Export decisions.

# 3. Preview. This is the default and copies nothing.
python -m framedex.darktable collect shoot.bound.json framedex-cull-decisions-1a2b3c4d5e6f.json \
  --source /Volumes/SSD-2024/2024-08-shoot

# 4. Copy into a new folder, within a budget.
python -m framedex.darktable collect shoot.bound.json framedex-cull-decisions-1a2b3c4d5e6f.json \
  --source /Volumes/SSD-2024/2024-08-shoot --export ~/darktable-in/2024-08-picks --max-mib 2048
```

Then import the new folder in darktable. Exit code 0 means done, 2 means refused, 130 means interrupted.

## bind

- Reads an fdx-cull version 1 manifest that the contact sheet would accept. Floats and integers above 2^53 are refused, because the browser would change them and the fingerprints would no longer agree.
- Binds every RAW frame on the sheet, leader or alternate, whose id is a bare file name or an exact absolute path directly inside `--source`. Absolute ids match the path as you typed it or its real path. Nothing else counts.
- Hashes each of those files through one handle on the folder without following links. The file must be a regular file of 1 byte to 2 GiB and must not change while it is read.
- Writes a new copy of the manifest with the hashes under `sheet.summary.fdx_darktable_binding`. Nothing else changes, so the sheet looks the same. Decisions exported from the copy carry its fingerprint and so bind to these hashes.
- Writes only `--out`, which must be new and outside the source folder. It never writes beside the originals.
- Reports what it did not bind: frames that are not RAW, RAW ids in another folder or in an unsupported form, folder RAWs named only in gaps and folder RAWs the manifest never names.

It refuses the whole run, writing nothing, when a bound frame is missing, linked, not a regular file, empty, too large, changes while it is read, or when its name is ambiguous. Ambiguous means another entry in the folder differs only in case or Unicode form, the folder name differs from the id in case or Unicode form, or two ids in the manifest name the same file. It also refuses an already bound manifest and a folder holding none of the sheet's RAW frames.

RAW means `.cr2`, `.cr3`, `.nef`, `.arw`, `.raf`, `.rw2`, `.orf` or `.dng` in any case, the set the indexer knows.

## collect

- Accepts only version 2 decisions from the contact sheet whose `manifest_sha256` equals the bound manifest's fingerprint, computed exactly as the page does it. Demo decisions, version 1, decisions for the unbound manifest and decisions with missing, repeated, unknown or extra fields are refused, as are swaps to a frame outside the stack and pins on unpicked stacks.
- Takes the `chosen` frame of every stack marked `picked`, including a swapped alternate. A second look flag is not a pick. A picked JPEG is listed as `not_raw` and its RAW partner is never taken in its place. A picked RAW that was not bound is listed as `unbound`.
- Checks each selected file again in `--source` by exact name, type, size and, in a preview, SHA-256. `--source` may be a different path from bind, such as the same drive mounted elsewhere. A file with other bytes, a missing file or a new name clash refuses the run.
- Lists, but never reads or copies, existing sidecars next to a selected RAW in the source (`NAME.CR3.xmp` or `NAME.xmp`). They stay where they are.

Without `--export` it prints the picked count, swaps, files, bytes, budget and every omission, and writes nothing.

## --export

- The folder must be new, its parent must exist and it must be outside the source folder.
- The selection plus XMPs and report must fit `--max-mib` (default 2048) and leave 512 MiB free on the target disk.
- Each RAW is copied with the bytes hashed as they are copied and compared with the bound hash. Its modification time is kept.
- Each RAW gets a new `NAME.CR3.xmp`, the sidecar name darktable reads, with only `xmp:Rating="3"` and the tag `framedex-picked`. No model rating, description or other metadata goes in.
- `framedex-collection.json` records the manifest and decisions fingerprints, each copied file with its stack, id, bytes and SHA-256, and the omissions.
- Files are created exclusively and never replace anything. A hidden `.framedex-incomplete` marker exists only while the export runs. On an error, a changed source or Ctrl-C the run removes the files it created and then the folder. If the process is killed outright, a folder still holding the marker is incomplete. Delete it and run again.

A finished folder holds only regular top-level RAW files under their original names, their XMPs and the report.

## Limits

- One source folder per manifest. RAW frames from other folders are reported, not bound. Bare ids are trusted to mean files in the folder you name.
- Ids with a backslash, a NUL, empty, `.` or `..` segments, or a hidden file name are not bound.
- Hashes prove that the bytes are the ones bound. They do not prove who wrote the manifest or the decisions. Someone who edits both files can point the run at other files in the folder.
- A preview reads every selected file in full. A large selection takes as long as reading it.
- The XMP has not been checked against a real darktable import, and no camera's RAW support has been tested. Tests use synthetic files only.
- Existing darktable or Lightroom edits in the source are not carried into the new folder.
- Removable and network file systems, exFAT, case-insensitive volumes and macOS were not tested. Exclusive creation and link refusal rely on POSIX `O_EXCL` and `O_NOFOLLOW`. Windows is not supported.
- Nothing here renders, judges or edits a frame.

## Tests

`tests/test_darktable.py` builds a synthetic card folder and manifest with `framedex.cull`. When `node` is on PATH it also runs the contact sheet's own script to validate the bound manifest, compute its fingerprint and export decisions, then previews and exports them in Python. Without `node` that one test is skipped.
