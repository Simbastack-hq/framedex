# RAW previews for whole-shoot review

Experimental and unreleased. Run it from source. The output may change.

The [cull manifest](cull.md) and the [contact sheet](contact-sheet.md) never open a path on disk, so RAW frames stay offline until you attach a picture of them. `python -m framedex.cull_previews` is an optional local step that makes those pictures. It reads RAW files from one folder you choose and writes small JPEG previews into a new folder. You then attach the previews in the browser yourself.

It picks nothing and rejects nothing. It only makes pictures to look at.

## Usage

```sh
python -m framedex.cull_previews /Volumes/SSD-2024/2024-08-shoot --output ~/fdx-previews/2024-08-shoot --max-mib 256
```

It needs the `images` extra (`uv pip install -e '.[images]'`) and `exiftool` on your PATH, the same as indexing stills. No other install.

Then open `tools/contact-sheet.html`, load the `shoot.json` written by `python -m framedex.cull`, choose **Attach previews** and pick the files in the output folder.

## What it reads

- Only the folder you name on the command line. Never a path from a manifest, a query result or a sidecar.
- Only files directly inside that folder. Subfolders are not read.
- Only regular files with a RAW extension the indexer knows, in any case. These are `.cr2`, `.cr3`, `.nef`, `.arw`, `.raf`, `.rw2`, `.orf` and `.dng`.
- Symlinks, hidden files, folders, special files and other formats are counted and skipped.

The picture comes from the JPEG preview the camera embedded in the RAW, pulled out with `exiftool` the same way `fdx` does it. Nothing decodes the sensor data.

## What it writes

- One JPEG per RAW, named by appending `.jpg` to the full file name. `IMG_0412.CR3` becomes `IMG_0412.CR3.jpg`.
- At most 800 pixels on the long edge, turned upright and re-encoded with no EXIF, GPS, colour profile, comment or other metadata.
- Only into a new folder. The command refuses an output path that already exists, an output inside the source folder and an output whose parent folder does not exist.
- Each file is created new. An existing file is never replaced.

Originals are only read. Nothing is written next to them.

## Orientation

When the embedded preview carries its own orientation tag that says to turn or flip, that tag is used. Otherwise the orientation recorded on the RAW is read with `exiftool` and applied. Many cameras record the turn only on the RAW, so a portrait frame would otherwise come out on its side.

## Disk budget

`--max-mib` caps the total size of all previews in one run. The default is 256 MiB.

- Each preview is encoded in memory and written only if it still fits.
- Files are handled in name order. Once one preview does not fit, it and every later file are skipped and counted. No time is spent extracting previews that cannot be written.
- Temporary work holds one embedded preview at a time in the system temporary folder and is deleted straight after.

To include the rest, run again with a larger budget into another new folder.

## The report

The command prints how many previews it wrote and how much space they use. It also counts each kind of skip.

- No embedded preview. The RAW carries no JPEG preview that `exiftool` could find.
- Failed or unreadable. The preview is corrupt or is not a JPEG, `exiftool` timed out, the file changed during the run or the preview name is too long for the file system.
- Ambiguous names. Two RAW files whose names differ only in letter case or Unicode form, such as `IMG_1.CR3` and `img_1.cr3`. Both are skipped, because their preview names would collide on many file systems and a person could not tell them apart in the browser.
- Over the budget.
- Not read. Symlinks, folders or special files, hidden files and other formats.

Names of skipped files are listed with control characters escaped. Exit code 0 means the run finished, even if some files were skipped. Code 1 means the source folder could not be listed. Code 2 means the run was refused before any preview was made.

## Limits

- A preview is the camera's own JPEG, not a RAW development. Its crop, white balance and picture style follow the camera settings and may differ from your edit.
- A RAW without an embedded preview gets no preview. There is no fallback decoder.
- A camera that stores an already turned preview without saying so would come out turned twice. Orientation has been checked with synthetic files only, not with real cameras.
- The colour profile is dropped. A wide-gamut embedded preview may look a little duller than in your editor.
- One folder per run. A shoot spread over several folders needs one run and one new output folder for each. The contact sheet matches previews by file name only, so equal names from different folders stay ambiguous there.
- A RAW card shows its preview only in a contact sheet that matches `NAME.CR3.jpg` to the record `NAME.CR3`. See [contact-sheet.md](contact-sheet.md) for the current matching rules.
- The check that a file is a regular file happens just before it is read. A file swapped for a symlink in that instant could still be read. Run it on folders you control.
- The budget counts file bytes, not the extra space a file system reserves per file.
- Previews show private frames. They stay on your machine, and the command makes no network or model calls. Delete the output folder when you are done.
- The tests mock `exiftool` and use synthetic images. No real camera files are part of the test suite.
