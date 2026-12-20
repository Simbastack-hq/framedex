# Selects

Experimental and unreleased. `fdx-selects` is in the source tree after v0.2 and is not part of a tagged release. Install from source to try it, and expect the output format to change. Progress is tracked in [issue #32](https://github.com/Simbastack-hq/framedex/issues/32).

`fdx-selects` turns the output of `fdx-query --json` into a candidate report: a short list of photos and clips to review.
It is not a per-file account of the archive. Some inputs are named in `omitted`, others are only counted and some are not mentioned at all, as described under [What is left out](#what-is-left-out).
It reads only the JSON on stdin.
It never opens a path in that JSON, writes no files and makes no network or model calls.

This is a fixed baseline built from metadata.
It does not look at pixels, judge composition or learn your taste.
You can reject every suggestion.

## Usage

```sh
fdx-query /Volumes/SSD-2024 --json | fdx-selects
fdx-query /Volumes/SSD-2024 --json | fdx-selects \
    --month 2024-08 --keyword migration --photos 20 --videos 5
```

| Flag | Meaning |
|---|---|
| `--month YYYY-MM` | Keep items recorded in this month. The `creation_time` text is read as written with no timezone conversion. It must start with a real calendar date such as `2024-08-14`, optionally followed by `T` or a space, a valid time and `Z` or an offset written `+05`, `+0530` or `+05:30` with hours 00 to 23 and minutes 00 to 59. Missing or malformed values such as `2024-08`, `2024-08-bad`, `2024-08-32`, `2024-02-30` or an offset like `+24:00` or `+12:60` never match. |
| `--keyword WORD` | Keep items whose `keywords` list holds this exact word, ignoring case. Repeat the flag to require several words. |
| `--photos N` | Show at most N photos. Default 20. Zero is allowed. |
| `--videos N` | Show at most N clips. Default 10. Zero is allowed. |

The input must be a JSON array in UTF-8. These exit with code 2 and print nothing on stdout.

- Bad JSON, invalid UTF-8 or a lone surrogate escape
- A repeated key in one object
- NaN, Infinity, a number that overflows a float or a number literal longer than 32 characters
- Lists and objects nested more than 64 levels deep
- Any top-level value other than an array

Rejection is all or nothing. One bad value anywhere rejects the whole stream, valid records included.
This includes a single sidecar with `.nan` or `.inf` in its YAML: `fdx-query --json` writes that as `NaN` or `Infinity`, and `fdx-selects` then exits with code 2 and returns no shortlist at all. Fix or narrow the query to skip that sidecar and run again.

The error names the problem and never repeats a path or other value from the input.

## How items are ranked

1. Editor keep
2. Model keep
3. Editor review
4. Model review
5. No valid rating

An editor rating is a valid `user_rating` set through fdx-mcp.
A model rating is the indexer's `rating`.
Inside each tier items sort by the recorded time text, then by id.
Items with an unknown time come last in their tier.
The same records always give the same output, whatever their order. The one exception is that entries without a usable id are named by their position.
The ranking orders candidates for review. It is not meant to account for every file.

## What is left out

Items are left out in three ways.

- Named in `omitted` with a reason from the table below. `summary.omitted_by_reason` counts those entries. Each id appears once with its reason, plus one `duplicate_path` entry per extra row.
- Counted only. Candidates that miss `--month` or `--keyword` add to `summary.not_matching_filters`, and ranked items past `--photos` or `--videos` add to `not_shown_over_limit`. Neither is named.
- Not mentioned. Alternates leave with their group's pick. When a valid pick is later omitted (for example `model_cull`, `unknown_date` or `unknown_media_type`), misses a filter or falls past the limit, its alternates are not listed anywhere, in `omitted` or the counts. Group problems found before a pick is chosen (`group_incomplete`, `group_primary_missing`, `group_ambiguous`, `group_primary_culled`) still name every member.

| Reason | Why |
|---|---|
| `editor_cull` | The editor rejected it. Culls never appear in the list. |
| `model_cull` | The model rated it cull and the editor did not override that. |
| `unknown_date` | `--month` was set and the item has no readable recorded month. |
| `duplicate_path` | The id appeared more than once. One entry per extra row. See below for which row is kept. |
| `malformed_record` | The entry is not a JSON object. Its id is its position, like `#3`. |
| `no_identifier` | No usable `path`, and not a Photos asset with a sidecar path. |
| `unknown_media_type` | `media_type` is set to something other than `image` or `video`. |
| `malformed_group` | The `group` field lacks a usable `id` or a true or false `primary`. |
| `group_incomplete` | The id is connected to a row carrying `group.incomplete`, which the indexer sets while it re-assesses a group. See below. Left out until a later run finishes the group. An id the editor culled is still listed as `editor_cull`. |
| `group_primary_missing` | The group's primary is not in the input. No primary is invented. |
| `group_ambiguous` | More than one member claims to be the primary. |
| `group_primary_culled` | The editor culled the primary and kept no other frame. |

Framedex checks duplicate records and group integrity before it filters candidates. The `omitted` list can therefore include paths from other months or unrelated keywords. The filters limit selections only. Treat the whole report as private. Candidates that fail only the month or keyword filter count toward `summary.not_matching_filters` and are left out of the list.
A missing `media_type` is read as video, the same as fdx-query, and the evidence says so.

## Repeated ids

When several rows share an id, exactly one is kept, whatever their order in the input.
Rows are compared in this order and the first one wins.

1. An editor `cull`, then editor `review`, then editor `keep`, then no valid editor rating.
2. A model `cull`, then model `review`, then model `keep`, then no valid model rating.
3. The row's JSON text with sorted keys, as a final tie break.

So an editor cull on any copy always removes the item, inside a group too.
If that row has a broken `group`, the reason is still `editor_cull`.
If the culled row is a group primary, the rest of the group is treated as described under bursts below.
The kept item's evidence says how many rows were merged.

## Bursts and RAW and JPEG pairs

Members that share a group id in the same folder become one item.
The same group id in another folder is a different group.
The pick is the group primary.
If the editor kept another frame in the group, that frame becomes the pick and its evidence notes that its assessment was copied from the primary.
The other members are listed in `alternates` unless the editor culled them.
Members that fdx-query did not return are not listed.
If any row has `group.incomplete` set to anything other than false, the indexer was interrupted mid re-assessment. Before repeated ids are merged, Framedex links each id to every group that any of its rows names with a usable id, even when that row's `primary` is missing or not true or false, then follows those links in both directions as far as they go. Every id reached is omitted as `group_incomplete` and is never a pick or an alternate. That covers an id whose kept row has no group, or names another group, when any other row of it sits in an affected group, and it covers chains through overlapping groups. A row with no usable group id links nothing, so only its own id is omitted. A group with the same id in another folder is a different group and is not affected. Re-run the indexer on that folder to finish it.
`--month` and `--keyword` are checked on the pick only. Alternates ride along with their pick and are not filtered on their own.

## Output

Each item keeps only what a reviewer needs.

```json
{
  "id": "/Volumes/SSD/2024-08/IMG_0001.CR3",
  "media_type": "image",
  "rating": "keep",
  "rating_source": "editor",
  "creation_time": "2024-08-14T07:23:11",
  "scene": "Wildebeest crossing a river at dawn.",
  "group": {"kind": "raw_jpeg", "id": "g1"},
  "alternates": ["/Volumes/SSD/2024-08/IMG_0001.JPG"],
  "evidence": [
    "editor rated keep",
    "raw_jpeg group g1: 1 alternate(s) stacked",
    "recorded month 2024-08 matches",
    "keyword(s) matched: migration"
  ],
  "rank": 1
}
```

`summary` holds the filters, input count, unknown date count and a block for photos and for videos with `requested`, `eligible`, `returned`, `shortfall` and `not_shown_over_limit`.
When there is too little material the list is shorter and `shortfall` says by how much.

## Try it with synthetic data

```sh
echo '[
 {"path": "/demo/a.jpg", "media_type": "image", "rating": "keep",
  "creation_time": "2024-08-14T07:00:00", "keywords": ["Migration"]},
 {"path": "/demo/b.jpg", "media_type": "image", "rating": "keep",
  "user_rating": "cull", "creation_time": "2024-08-14T07:01:00",
  "keywords": ["migration"]},
 {"path": "/demo/c.mov", "rating": "review", "creation_time": "",
  "keywords": ["migration"]}
]' | fdx-selects --month 2024-08 --keyword migration --photos 5
```

`a.jpg` is returned with a shortfall of 4.
`b.jpg` is omitted as `editor_cull`.
`c.mov` is omitted as `unknown_date`.

## Limits

- Metadata only. Two sharp frames with the same rating rank by time, not by quality.
- Scene descriptions on alternates are copies of the primary's description.
- The output contains full paths and descriptions from your archive. Treat it as private.
- Time sorting compares the text as written, so mixed offsets or a space instead of `T` can change the order within a tier.
- If `fdx-selects` is not found after updating the source, reinstall with `uv pip install -e .` so the new command is registered.
