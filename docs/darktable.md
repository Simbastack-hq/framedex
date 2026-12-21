# Verified picks for darktable

Experimental and unreleased. Run it from source. The formats may change. Design: [2026-12-21-darktable.md](superpowers/specs/2026-12-21-darktable.md).

`python -m framedex.darktable` takes the RAW frames you picked on the [contact sheet](contact-sheet.md) and, only when you ask, copies exactly those files into a new folder for a first darktable import. Every file is matched by its exact name in one folder you name and by a SHA-256 of its bytes, never by a similar name, a timestamp or a volume label.

It does not render, edit or launch darktable. You import the folder yourself. It uses no network and no model, and it adds no dependencies. Optional previews rendered with darktable are a separate command, described in [darktable-preview.md](darktable-preview.md).

## Usage

Start from `fdx-query` records for the one shoot folder. `fdx-query` gives each record the real path of its original, and `bind` takes only RAW ids directly inside `--source`. So query the shoot folder and pass that same folder to `bind`. A query of the whole drive works too, but RAW frames in other folders are reported, not bound.

```sh
# 0. Records and manifest for one shoot folder.
fdx-query /Volumes/SSD-2024/2024-08-shoot --json > records.json
python -m framedex.cull --photos 100 < records.json > shoot.json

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

Then import the new folder in darktable yourself. Exit code 0 means done, 2 means refused, 130 means interrupted.

Previews you attach on the contact sheet, including those from [`cull_previews`](cull-previews.md), are matched by file name only, so treat them as advisory. Two cards can reuse a name. Before you import, check the names listed under `files` in the step 3 preview against the originals. The copy itself is checked by hash, not by name.

## bind

- Reads an fdx-cull version 1 manifest that the contact sheet would accept. Floats and integers above 2^53 are refused, because the browser would change them and the fingerprints would no longer agree.
- Binds every RAW frame on the sheet, leader or alternate, whose id is a bare file name or an exact absolute path directly inside `--source`. Absolute ids match the path as you typed it or its real path. Nothing else counts.
- Hashes each of those files through one handle on the folder without following links. The file must be a regular file of 1 byte to 2 GiB and must not change while it is read. It reads no more than the size the folder listing showed plus one byte, so a file that grows is refused as soon as it passes that size.
- Writes a new copy of the manifest with the hashes under `sheet.summary.fdx_darktable_binding`. Nothing else changes, so the sheet looks the same. Decisions exported from the copy carry its fingerprint and so bind to these hashes.
- Writes only `--out`, which must be new and outside the source folder. It never writes beside the originals. The file is readable by you only (0600), whatever your umask.
- Reports what it did not bind: frames that are not RAW, RAW ids in another folder or in an unsupported form, folder RAWs named only in gaps and folder RAWs the manifest never names.

It refuses the whole run, writing nothing, when a bound frame is missing, linked, not a regular file, empty, too large, changes while it is read, or when its name is ambiguous. Ambiguous means another entry in the folder differs only in case or Unicode form, the folder name differs from the id in case or Unicode form, or two ids in the manifest name the same file. It also refuses an already bound manifest and a folder holding none of the sheet's RAW frames.

RAW means `.cr2`, `.cr3`, `.nef`, `.arw`, `.raf`, `.rw2`, `.orf` or `.dng` in any case, the set the indexer knows.

## collect

- Accepts only version 2 decisions from the contact sheet whose `manifest_sha256` equals the bound manifest's fingerprint, computed exactly as the page does it. Demo decisions, version 1, decisions for the unbound manifest and decisions with missing, repeated, unknown or extra fields are refused, as are swaps to a frame outside the stack and pins on unpicked stacks.
- Takes the `chosen` frame of every stack marked `picked`, including a swapped alternate. A second look flag is not a pick. A picked JPEG is listed as `not_raw` and its RAW partner is never taken in its place. A picked RAW that was not bound is listed as `unbound`.
- Checks each selected file again in `--source` by exact name, type, size and, in a preview, SHA-256. `--source` may be a different path from bind, such as the same drive mounted elsewhere. A file with other bytes, a missing file or a new name clash refuses the run.
- Lists, but never reads or copies, existing sidecars next to a selected RAW in the source (`NAME.CR3.xmp` or `NAME.xmp`). They stay where they are.

Without `--export` it prints the picked count, swaps, files, bytes, budget and every omission, and writes nothing. The bytes are everything an export would write: the RAW files, their XMPs and the report. The export checks its budget against that same total, so "fits" in a preview means the export fits too (unless the decisions or the source change in between).

## --export

- The folder must be new, its parent must exist and it must be outside the source folder.
- The selection plus XMPs and report must fit `--max-mib` (default 2048) and leave 512 MiB free on the target disk.
- The folder is created 0700 and every file in it 0600, readable by you only, whatever your umask.
- Each RAW is copied with the bytes hashed as they are copied and compared with the bound hash. Its modification time is kept. The copy reads no more than the bound size plus one byte, so a source file that grows is refused before any extra byte is written.
- Each RAW gets a new `NAME.CR3.xmp`, the sidecar name darktable reads, with only `xmp:Rating="3"` and the tag `framedex-picked`. No model rating, description or other metadata goes in.
- `framedex-collection.json` records the manifest and decisions fingerprints, each copied file with its stack, id, bytes and SHA-256, and the omissions.
- Files are created exclusively and never replace anything. A hidden `.framedex-incomplete` marker exists only while the export runs. On an error, a changed source or Ctrl-C the run removes the files it created and then the folder. If the process is killed outright, a folder still holding the marker is incomplete. Delete it and run again.

A finished folder holds only regular top-level RAW files under their original names, their XMPs and the report.

## Checked in darktable

One manual check, separate from the test suite, on Linux x86_64 with darktable 5.8.0. Copies of public CC0 sample files from raw.pixls.us, one Nikon NEF and one Sony ARW, were imported into a fresh in-memory darktable catalogue. Both imported with three stars.

That is all it shows. It says nothing about the `framedex-picked` tag, other cameras, macOS, an existing library, earlier edits or whether the picks match your taste.

## Optional previews

`python -m framedex.darktable_preview` is optional and separate. It works on one collected frame, needs an installed darktable 5.8 pair that you trust and name explicitly, and renders from a disposable copy. It makes a neutral preview and, if you ask, a +1 EV one. It changes neither the source frame nor your darktable library. Usage and limits are in [darktable-preview.md](darktable-preview.md).

## Limits

- One source folder per manifest. RAW frames from other folders are reported, not bound. Bare ids are trusted to mean files in the folder you name.
- Ids with a backslash, a NUL, empty, `.` or `..` segments, or a hidden file name are not bound.
- A `--source`, `--out` or `--export` path where `..` comes after a link is refused, because the system would resolve it to a different place than the path reads. Give the path without `..`. A plain `..` with no link before it is fine.
- Hashes prove that the bytes are the ones bound. They do not prove who wrote the manifest or the decisions. Someone who edits both files can point the run at other files in the folder.
- A preview reads every selected file in full. A large selection takes as long as reading it.
- Darktable import was checked once by hand, for one Nikon and one Sony file on Linux (see [Checked in darktable](#checked-in-darktable)). Other cameras, the tag and macOS are unchecked. The automated tests use synthetic files only.
- Existing darktable or Lightroom edits in the source are not carried into the new folder.
- Removable and network file systems, exFAT, case-insensitive volumes and macOS were not tested. Exclusive creation and link refusal rely on POSIX `O_EXCL` and `O_NOFOLLOW`. Windows is not supported.
- `python -m framedex.darktable` never renders, judges or edits a frame and never launches darktable.

## Tests

`tests/test_darktable.py` builds a synthetic card folder and manifest with `framedex.cull`. When `node` is on PATH it also runs the contact sheet's own script to validate the bound manifest, compute its fingerprint and export decisions, then previews and exports them in Python. Without `node` that one test is skipped.
