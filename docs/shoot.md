# Review one folder

Experimental and unreleased. Run it from a source checkout. The output may change.

```sh
python -m framedex.shoot /Volumes/SSD-2024/2024-08-shoot --output ~/fdx-review/2024-08-shoot
```

Then open `index.html` in the new folder. The command prints its address and does not open it for you. The page is the [contact sheet](contact-sheet.md) with your shoot already loaded, so there is no JSON to open and no preview to attach. It runs from disk with no server and no network.

It needs the `images` extra (`uv pip install -e '.[images]'`), the photo ranking in `framedex.photo_rank`, and `exiftool` on your PATH when the folder holds RAW files.

## Reviewing

- **Suggested** opens first. It is about 20% of the shoot, ranked on your computer from the small previews. Each card says why. The ranking does not know your taste.
- **All** holds every photo that has a preview, in file name order. Check it for what the first pass missed.
- **Second look**, **Picked**, undo, pins, the larger view and the keys work as in the contact sheet. Nothing starts picked.
- A RAW and a JPEG with the same name are one stack. The RAW leads and the JPEG is its alternate.
- **See the N left out** lists everything in the folder that is not on the sheet, with the reason.

The page saves nothing by itself. Choose **Export decisions** and keep the file. To carry on, open the same `index.html` and choose **Menu** then **Open decisions…**.

Decisions open only on the exact shoot they came from. The page binds them to every path, file size and preview picture, so another photo that reuses the name `IMG_0412.JPG` is refused. They are also refused after a new run whose ranking, `--budget` or folder contents differ. Keep the review folder until you are done.

## Options

| Option | Meaning |
|---|---|
| `--output` | New folder outside the source. Its parent must exist. Required |
| `--budget 60` | How many stacks to suggest, instead of about 20% |
| `--max-mib 512` | Limit for all previews together. The default is 256 |

## What it reads

Only regular files directly inside the folder you name: `.jpg`, `.jpeg`, `.png` and the RAW formats listed in [cull-previews.md](cull-previews.md). Originals are only read. Symlinks, subfolders, hidden files and other formats are listed as left out.

## What it writes

| File | Holds |
|---|---|
| `index.html` | The review page. Written last, so a folder without it is an unfinished run |
| `previews/` | One upright JPEG per photo, at most 800 pixels long, without EXIF, GPS or colour profile |
| `ranking.json` | The ranking under opaque ids like `f0001`, with reason, sharpness and scene. No file names |
| `frames.json` | The private map from those ids to the original paths |

The folder is readable only by you. The page, `frames.json` and the previews hold private paths and pictures, so keep them local. The page needs `previews/` beside it. Move or delete the whole folder together.

A failed run, or one stopped with Ctrl-C, removes the folder it made. A killed process or a power cut can leave a folder without `index.html`, which is safe to delete.

Photos are handled in name order. Once a preview does not fit `--max-mib`, that photo and every later one are left out as `preview_budget_full`. Run again with a larger limit and a new output folder to include them.

Exit code 0 means the page was made, even if some photos were left out. Code 1 means the run failed, 2 means it was refused before writing anything and 130 means it was interrupted.

## Adding a local vision pass

`framedex.shoot.run` takes an optional `refine(previews, ranked, budget)`. It is called after the ranking and before the page is made, and returns the same rows in its own order with its own reasons. A result that drops, repeats or invents a photo is refused. The command line does not use it yet. A `refine` that raises ends the run, so it should return `ranked` unchanged when its model fails.

## Limits

- The generated page has been checked with Node and Python tests on synthetic pictures, not yet in a browser or with real camera files.
- Capture time is not read. Photos follow file name order, so two cameras or a counter that rolled over will not interleave by time.
- At most 12,000 photo files and 100,000 folder entries per run. The ranked previews are held in memory, within `--max-mib`.
- HEIC, TIFF and WebP are left out. So is a name with a backslash, which the page could not show whole.
- A RAW shows the JPEG its camera embedded, not a development. A RAW without one is left out.
- Previews are too small to judge critical focus. Check the original before you deliver.
- A photo swapped for a symlink in the instant before it is read could still be followed. Use folders you control.
