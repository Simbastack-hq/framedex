# Review one folder

Experimental and unreleased. Run it from a source checkout. The output may change.

```sh
python -m framedex.shoot /Volumes/SSD-2024/2024-08-shoot --output ~/fdx-review/2024-08-shoot
```

Then open `index.html` in the new folder. The command prints its address and does not open it for you. The page is the [contact sheet](contact-sheet.md) with your shoot already loaded, so there is no JSON to open and no preview to attach. It runs from disk with no server and no network.

It needs the `images` extra (`uv pip install -e '.[images]'`), and `exiftool` on your PATH when the folder holds RAW files.

## Reviewing

- **Suggested** opens first. It is about 20% of the shoot, [ranked on your computer](photo-rank.md) from the small previews. Each card says why. The ranking does not know your taste.
- **All** holds every photo that has a preview, in file name order. Check it for what the first pass missed.
- **Second look**, **Picked**, undo, pins, the larger view and the keys work as in the contact sheet. Nothing starts picked.
- A RAW and a JPEG with the same name are one stack. The RAW leads and the JPEG is its alternate.
- **See the N left out** lists everything in the folder that is not on the sheet, with the reason.

The page saves nothing by itself. Choose **Export decisions** and keep the file. To carry on, open the same `index.html` and choose **Menu** then **Open decisions…**.

Decisions open only on the exact shoot they came from. The page binds them to every path, file size and preview picture, so another photo that reuses the name `IMG_0412.JPG` is refused. They are also refused after a new run whose ranking, `--budget`, `--model` answers or folder contents differ. Keep the review folder until you are done.

## Options

| Option | Meaning |
|---|---|
| `--output` | New folder outside the source. Its parent must exist. Required |
| `--budget 60` | How many stacks to suggest, instead of about 20% |
| `--max-mib 512` | Limit for all previews together. The default is 256 |
| `--model NAME` | Let a vision model already running on this computer reorder up to 8 photos around the cutoff. Off by default |
| `--port 8077` | Port of that model's server on `127.0.0.1`. Only with `--model` |

## What it reads

Only regular files directly inside the folder you name: `.jpg`, `.jpeg`, `.png` and the RAW formats listed in [cull-previews.md](cull-previews.md). Originals are only read. Symlinks, subfolders, hidden files and other formats are listed as left out. Sidecars, ratings and earlier picks are never read.

## What it writes

| File | Holds |
|---|---|
| `index.html` | The review page. Written last, so a folder without it is an unfinished run |
| `previews/` | One upright JPEG per photo, at most 800 pixels long, without EXIF, GPS or colour profile |
| `ranking.json` | The ranking under opaque ids like `f00001`, with reason, sharpness, scene and any model note. No file names |
| `lists.json` | The suggestions and the sharpest photos, frozen for a blind comparison. Ids only |
| `frames.json` | The private map from those ids to the original paths, left-out photos included |

The folder is readable only by you. The page, `frames.json` and the previews hold private paths and pictures, so keep them local. The page needs `previews/` beside it. Move or delete the whole folder together.

Ids number the photo files in name order. They hold for one run. Adding or removing a photo shifts them, so always use the `frames.json` from the same folder.

A failed run, or one stopped with Ctrl-C, removes the folder it made. A killed process or a power cut can leave a folder without `index.html`, which is safe to delete.

Photos are handled in name order. Once a preview does not fit `--max-mib`, that photo and every later one are left out as `preview_budget_full`. Run again with a larger limit and a new output folder to include them.

Exit code 0 means the page was made, even if some photos were left out. Code 1 means the run failed, 2 means it was refused before writing anything and 130 means it was interrupted.

## A local vision pass

```sh
python -m framedex.shoot /Volumes/SSD-2024/2024-08-shoot --output ~/fdx-review/with-model --model my-vision-model
```

Start the model server yourself first. Framedex never starts one, looks for one or downloads a model. After the ranking, at most 8 photos from around the cutoff, normally the last 4 suggestions and the next 4 photos, go to `127.0.0.1` in exactly two requests, however large the shoot is. The model sees the small previews without metadata, numbered "Image 1" onwards. It gets no file names, ids, scores or ratings. See [photo-vision.md](photo-vision.md) for the server it needs and the full list of checks.

- Those photos trade places with each other. Every other photo stays where it was.
- The model can move a photo from below the cutoff into the suggestions, and another one out. The number of suggestions stays the same. When everything that could be scored is already suggested, only the order of the first 8 changes.
- It does not see suggestions far above the cutoff or photos far below it. See [what is compared](photo-vision.md#what-is-compared).
- Photos that could not be scored are never sent. With fewer than two scored photos the run is refused and leaves no page.
- A compared card shows the model's one-line note first, then the ranking's own reason and the earlier place.
- If the model is missing, slow or gives a malformed answer, the run fails with the reason and leaves no page. Run again without `--model` for the ranking alone. It never falls back silently.

## Compare it with your own picks

`lists.json` holds what the page suggests and an equally long list of the sharpest photos, ready for the [blind cull trial](cull-trial.md). It is written before the page, so nothing you pick can reach it. Pick from the whole shoot without looking at Suggested first, or your picks will lean towards it.

Write `picks.json` as described there, with the ids from `frames.json`, then score it.

```sh
python -m framedex.cull_trial score ~/fdx-review/2024-08-shoot/lists.json < picks.json
```

- **Pairs.** A RAW + JPEG pair is one entry under its `stack` id. The JPEG alternate is in `frames.json` but outside the trial, so its own id is not in `lists.json`. If you picked it, write the `stack` id.
- **Bursts.** Burst frames are not stacked. Each is its own entry, and near repeats rank late. Group them in one scene in `picks.json`.
- **Ties.** Equal scores go by id, so by file name, in both lists.
- **Photos without a preview.** They stay in the pool and in neither list, so picking one counts as a miss for both.
- **With `--model`.** The suggestions include the model's changes, so the score is for the ranking and the model together.
- **Photos too thin to score.** They are on the sheet under All, marked "Not scored", and in the pool, but never suggested. They can leave fewer suggestions than `--budget`. If no photo can be scored, nothing is suggested and there is no `lists.json`.
- **Other left-out files**, such as video, HEIC and symlinks, are not in the pool. Count picks among them yourself.
- **Time.** Neither capture time nor your review time is recorded. Time yourself if you want to compare effort.

## Limits

- The automated checks use synthetic pictures. In headless Chromium we checked upright previews, the suggestion count, picking, undo, decision export and reopen, and rejection of decisions from another shoot. The offline page made no remote requests. A local model completed both passes on three synthetic pictures. Safari, real camera files and an existing library remain untested.
- No accuracy or time saving has been measured.
- Capture time is not read. Photos follow file name order, so two cameras or a counter that rolled over will not interleave by time.
- At most 12,000 photo files and 100,000 folder entries per run. The ranked previews are held in memory, within `--max-mib`.
- HEIC, TIFF and WebP are left out. So is a name with a backslash, which the page could not show whole.
- A RAW shows the JPEG its camera embedded, not a development. A RAW without one is left out.
- Previews are too small to judge critical focus. Check the original before you deliver.
- A photo swapped for a symlink in the instant before it is read could still be followed. Use folders you control.
