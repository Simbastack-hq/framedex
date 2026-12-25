# Search a drive that is not plugged in

Experimental and unreleased. Run it from source. The format may change.

`python -m framedex.catalogue` copies the searchable text of your sidecars into one small file on your computer. You can then find a clip while its drive is in a drawer, and check later that the file on the reconnected drive is the one you found.

The catalogue is disposable. The sidecars stay the record. Delete the file at any time and rebuild it from them. Nothing is catalogued until you name a folder.

## Usage

```sh
# Create. --hash reads every original in full, so it is slow on a big drive.
python -m framedex.catalogue refresh /Volumes/SSD-A --db ~/fdx-catalogue.db --label "SSD A" --hash

# Search with the drive unplugged. Every term must match. Quote a phrase.
python -m framedex.catalogue search elephant "river bank" --db ~/fdx-catalogue.db
python -m framedex.catalogue search elephant splash --db ~/fdx-catalogue.db --timed-only

# See drives, ids, counts and the size of the catalogue.
python -m framedex.catalogue list --db ~/fdx-catalogue.db

# Replace one drive's snapshot after indexing more clips.
python -m framedex.catalogue refresh /Volumes/SSD-A --db ~/fdx-catalogue.db --drive d-0123456789ab

# Check one result on the reconnected drive, wherever it is mounted now.
python -m framedex.catalogue verify "/Volumes/SSD-A 1" --db ~/fdx-catalogue.db --drive d-0123456789ab --path 2024/clip.MOV

# Remove one drive.
python -m framedex.catalogue purge --db ~/fdx-catalogue.db --drive d-0123456789ab
```

Every command takes `--json`. `search` also takes `--drive`, `--rating` and `--limit`. Exit code 0 means done, and for `verify` only a verified original gives 0. Code 1 means `verify` did not verify it. Code 2 means the command was refused.

## Drives

A drive has a random id, made at the first refresh. The label is for people. It can change and two drives can share it. The id is stored only in the catalogue, never on the drive, so write it down if you want to keep it. After deleting the catalogue, `refresh --drive ID --label NAME` rebuilds under the same id.

Always name the same folder of the drive. Paths are stored relative to it.

- A refresh of a known drive is refused unless at least half of its old records are found again at the same path, with the same sidecar bytes or the same hashed original. This stops another disk with the same name from replacing it.
- A new drive is refused when its records match a drive already catalogued.
- Either is refused when even one original is not the file hashed earlier for that path or sidecar, however many others match. See [Copied sidecars and wrong originals](#copied-sidecars-and-wrong-originals).
- `--confirm-identity` overrides these checks. Use it after re-indexing a whole drive, after replacing originals on purpose, or for a real second copy.
- A folder without usable sidecars is refused, so an empty mount point never clears a snapshot.

A refused refresh leaves the old snapshot as it was.

### Copied sidecars and wrong originals

A sidecar copied to another folder looks the same there, but it still describes the file it was written for. With `--hash` the catalogue remembers the first original it hashed for each sidecar at each path. It also remembers the last original credited at each path, so an edited sidecar does not make it forget. If a later refresh finds other bytes, it is refused.

If you confirm, the folder is accepted but the old text is not credited to the new file.

- The record is marked `changed`. It keeps the hash of the file it describes, so `verify` says `different` for the new file and `verified` for the real one.
- Its text stays searchable and is labelled as text of an earlier version. Its rating is dropped, so `--rating` never finds it.
- Refreshing again does not clear the mark. Neither does an edited sidecar, a sidecar that was missing or skipped for a while and then returns, or a missing file.

To clear it, bring back the original and refresh with `--hash`. Or index the new file, so that it gets its own sidecar, and refresh with `--hash --confirm-identity` once. Without `--hash` a confirmation records no new file and the mark stays.

The catalogue cannot tell a new description from an edited copy of the old one. `--hash --confirm-identity` credits a sidecar that was only edited, rating included, to the new file. So confirm only after indexing.

A refresh without `--hash` cannot see a swap to another file of the same size. The record keeps the earlier hash and stays `present`, `verify` says `different`, and the next refresh with `--hash` is refused.

This memory starts with the first `--hash`. Before that, only a size that differs from the sidecar shows a wrong file. If the first hashed folder was itself the wrong one, purge the drive and start again from the right one.

## What a match means

All terms were found in the text of one record. `match` says what is known about time.

| match | Meaning |
|---|---|
| `timed` | Timed labels for every term overlap. The shared times are listed |
| `no_shared_time` | Every term has timed labels, but none overlap. Do not read it as one event |
| `time_unknown` | At least one term has no start and end. It is somewhere in the clip |
| `still` | A photo, so there is no timeline |

A description of a whole clip never proves a time. `selected_seconds` lists the frames the description was made from and is shown as that, not as a match time. A transcript block in a standard sidecar has a start in whole seconds and no recorded end, so it is shown as "from 65s, end unknown" and never counts as `timed`. `notable_timestamp` is a model's guess and is not used.

So the sidecars `fdx` writes today never give a `timed` match, and `--timed-only` finds nothing in them. Only records with a start and an end, like the JSON example below, can match in time. Framedex does not make those yet.

A timed label says its text applies to that interval, no more. Labels that only touch do not overlap. With one search term, `timed` lists every interval labelled with it.

Terms match from the start of a word, ignoring case. `eleph` finds `elephant`, `phant` does not. A term with letters outside ASCII matches anywhere. File paths are searched too.

## What verify means

| result | Meaning |
|---|---|
| `verified` | The SHA-256 equals the one recorded with `--hash` |
| `different` | The size or the content differs |
| `size_only` | The size matches but no hash was recorded. Not verified |
| `unknown` | A file is there but neither size nor hash was recorded. Not verified |
| `missing` | No file at that path |
| `blocked` | A link, a folder or an unreadable entry is in the way |

Search results also show the original's state at the last refresh.

- `present`. The file was there with the size its sidecar records.
- `size_unknown`. The file was there but the sidecar records no size.
- `changed`. The size or an earlier hash shows that the sidecar describes another version. The rating is dropped and the new file's hash is not recorded. A mark that rests on an earlier hash stays until it is cleared as described above, even while the file is missing.
- `missing` and `blocked`, as above.

`same bytes` lists other catalogued files with an equal hash, leaving out `changed` ones. A later refresh without `--hash` keeps the hash recorded for a path, even when the sidecar was edited.

## What it reads

Files ending in `.description.md` below the named folder, with YAML or JSON between the `---` lines. Hidden files and folders are ignored. Links are not followed.

Only these fields are used: `relative_path`, `path`, `description`, `keywords`, `visual`, `speech`, `selected_seconds`, `duration_seconds`, `size_bytes`, `media_type`, `rating`, `user_rating` and the primary flag of `group`. From the body only the Description, Transcript and English translation sections are used.

A JSON record with timed evidence looks like this.

```
---
{
  "relative_path": "2024/clip.MOV",
  "duration_seconds": 90,
  "size_bytes": 245678912,
  "description": "An elephant walks to the river.",
  "keywords": ["elephant", "river"],
  "rating": "keep",
  "selected_seconds": [4.5, 40],
  "visual": [{"start": 0, "end": 12.5, "text": "elephant on the bank"}],
  "speech": [{"start": 10, "end": 14, "text": "here it comes"}]
}
---
```

Times are seconds from the start of the clip, with `0 <= start < end`. A label whose times are contradictory or past the end of the clip keeps its text, loses its times and is counted as an unusable timing.

The original's path is found in this order:

1. `relative_path`, if given. It is relative to the folder you name, and the only way to catalogue sidecars kept apart from their originals. One that is absolute or leaves the folder is refused.
2. The file next to the sidecar, named like the sidecar without `.description.md`.
3. If that file is gone but `path` ends in the same file name, still the place next to the sidecar. The record is `missing` until the file is back.
4. Otherwise the sidecar is skipped, for example when it was renamed without its original.

`path` never decides where to look. It is relative to whatever folder was indexed at the time, so in the folder you name now it may lead to an unrelated file with the same name. If an original was moved without its sidecar, move the sidecar too.

These are skipped and reported:

- sidecars over 1 MiB, unreadable or malformed, including a YAML value that does not fit its declared type
- sidecars whose original cannot be located by the rules above, including Apple Photos assets
- sidecars that disagree about one original. None of them is kept
- links

Identical copies of a sidecar for one original count once and are reported as duplicates. If any sidecar was skipped, search says so, because a missing match then proves nothing.

## The file

One SQLite file, readable only by you, outside the catalogued folder. `--max-mib` limits its total size for a refresh, 64 MiB by default. During a change SQLite keeps a temporary `-journal` file beside it, which can be about as large again.

A refresh replaces a drive in one transaction. If it is interrupted, over the limit or fails, the old snapshot stays. A file that is not a Framedex catalogue is refused and left alone. So is one with another schema version. Delete that one and refresh again.

Schema version 3, in `user_version`, with `application_id` 0x46445843:

| Table | Columns |
|---|---|
| `drives` | `id`, `label`, `refreshed_at`, `skipped`, `duplicates`, `bad_timings` |
| `records` | `id`, `drive_id`, `relative_path`, `sidecar_sha256`, `size_bytes`, `original_sha256`, `original_state`, `media_type`, `rating`, `rating_source`, `copied_assessment`, `sampled_seconds` |
| `evidence` | `id`, `record_id`, `kind`, `start_s`, `end_s`, `text` |
| `claims` | `drive_id`, `claim`, `original_sha256` |
| `paths` | `drive_id`, `path_sha256`, `original_sha256`, `size_bytes`, `changed` |

`claim` is a digest of a sidecar's hash and path, `path_sha256` a digest of the path alone. Both tables outlive a record that disappears, hold no text and go when the drive is purged. Each edited or re-indexed sidecar adds a claim once it is hashed, and each hashed path adds one row to `paths`. Both count towards the size limit, so purge and rebuild if they ever fill it.

`kind` is `description`, `keywords`, `visual` or `speech`. An empty `start_s` or `end_s` means unknown.

## Limits

- No GPS, place names, faces, notes, media or absolute path fields are copied. The text itself is copied as written, so a description or transcript that mentions a name, a place or a path still holds it. Treat the catalogue as private.
- `verified` means the same bytes as at the hashed refresh. It does not prove that the sidecar described those bytes, only that the size agreed if one was recorded.
- An exact clone of a drive verifies like the original. The check compares content, not hardware.
- `--hash` starts over if it is interrupted.
- An unreadable subfolder refuses the whole refresh rather than dropping its records.
- Purging overwrites the text inside the file. It cannot erase backups, or old disk blocks on an SSD.
- Search reads every record each time. It matches words, not meaning. Speed on a large archive has not been measured.
- Needs macOS or Linux. Tested on Linux with synthetic files only.
