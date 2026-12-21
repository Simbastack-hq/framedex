# Blind cull trial

Experimental and unreleased. Run it from source. The format may change.

`python -m framedex.cull_trial` answers one question for a shoot you already picked: do the suggested frames cover the scenes you chose, compared with simply taking the sharpest frames, when you review the same number of frames?

It runs in two separate steps. Neither step opens media, calls a model or uses the network. `prepare` reads only stdin. `score` also opens the frozen lists file named on the command line, and never opens a path found inside input data. The same input always gives the same output.

1. `prepare` freezes two lists of equal length from the same pool. It never sees your picks.
2. `score` compares the frozen lists with your withheld picks, grouped by scene.

```sh
python -m framedex.cull_trial prepare < trial.json > lists.json
python -m framedex.cull_trial score lists.json < picks.json > report.json
```

Keep `picks.json` away from whatever builds `trial.json` and `lists.json`. Freeze `lists.json` before you open the picks.

## Step 1: prepare

The input is one JSON object.

- `format` must be `framedex-cull-trial-input/1`.
- `budget` is how many frames each list shows, a positive integer.
- `records` is a nonempty list with one object per frame in the pool.
- `sharpness` maps every record ID to a measured sharpness score, a finite number of zero or more. Higher is sharper. The README describes the Laplacian score the indexer writes. Scores are compared exactly as written: integers stay whole and decimals are never rounded through a float, so `9007199254740993` beats `9007199254740992`, `3e-400` beats `2e-400` and `-1e-400` counts as negative. A number literal may be at most 32 characters and no larger than the largest float (about `1.8e308`). There is no float floor for small values, so `1e-400` stays a tiny positive score, but the exponent must fit Python's exact `decimal` range: the exponent of the last digit may not be below `decimal.MIN_ETINY` (`-1999999999999999997` on 64-bit builds), and a zero may not carry an exponent above `decimal.MAX_EMAX` (`999999999999999999`). A token outside those bounds, such as `1e-9999999999999999999999`, is refused with exit 2 and an error that does not repeat it, never rounded.

Each record allows only these fields. Anything else is an error.

- `id` (required). An opaque ID of up to 64 ASCII letters, digits, `_` or `-`, starting with a letter or digit. Slashes, backslashes, colons, spaces and dots are refused, so a path, a drive-relative name such as `C:name`, a URL or a file name with an extension cannot pass. The same rule applies to every ID in this format: group IDs and kinds, the pool and both lists, scene names, scene frames and picks. The grammar cannot prove an ID is anonymous. Choosing pseudonyms is up to you.
- `model_rating` (optional). `keep`, `review` or `cull`, copied from the sidecar's model `rating`.
- `creation_time` (optional). The recorded capture time, as `fdx-query` prints it.
- `group` (optional). `id` and `primary` (true or false) are required, `kind` is optional. Group and kind values are opaque IDs too. Each group needs exactly one primary.

Editorial fields are refused by name: `user_rating`, `effective_rating`, `rating`, `rating_source`, `picked`, `export`, `xmp`, `sidecar`, `_sidecar_path`, `path` and `photos_uuid`. A plain `rating` is refused because a copied effective rating looks exactly like a model one. Name it `model_rating` only when it came from the model.

The output holds the budget, the sorted pool and the two lists.

- `suggested` is what [`framedex.cull`](cull.md) suggests from these records, built with no editor rating. One leader per stack, model keeps first, then model reviews, then unrated frames, each by recorded time and then ID. Model culls are never suggested.
- `sharpness` is the `budget` highest sharpness scores across the whole pool, ties broken by ID. It ignores groups, so it can take several frames of one burst. That is the plain baseline on purpose.

`prepare` fails with exit code 2 and nothing on stdout when:

- a field is outside the allowlist, or a value is missing, malformed, not finite or negative
- an ID repeats, a score is missing, or a score names an ID that is not a record
- a group has no primary or more than one
- the budget is larger than the pool, or the records cannot fill it with suggestions. A group contributes at most one eligible leader, its alternates stay stacked under it, and model culls are never suggested, so grouping alone or culls can leave fewer leaders than the budget. A three-frame group of one primary and two alternates with no model ratings gives one leader and fails at budget 2. The error gives the counts only.
- `framedex.cull` would leave a record out of the sheet, for example more than 200 alternates stacked under one group primary. The limit counts stacked alternates, not group members. A member the model rated `cull` while the primary is not a model cull is shown as its own stack and does not count, so a 202-frame group of one primary, 200 alternates and one such reject fits. Without that reject, a 202nd frame fails.

Error messages identify a field, a location or a count. They never echo arbitrary input. The only names they repeat are the expected `format` and the fixed field names of this format, such as the editorial fields above.

## Step 2: score

`score` reads the frozen lists file named on the command line and the picks on stdin.

- `format` must be `framedex-cull-trial-picks/1`.
- `scenes` maps each scene ID to `frames`, every pool frame in that scene, and `picks`, the frames you chose there. A scene may have no picks. At least one pick is needed overall.

Every frame belongs to at most one scene, and every frame and pick must be in the frozen pool. A pick must be one of its scene's frames. The lists must each hold exactly `budget` distinct frames from the pool. Anything else fails with exit code 2.

For each list the report gives:

- `frames`: how many distinct frames it actually shows, always the budget
- `exact_hits` out of `picks`, and `exact_recall`
- `scenes_covered` out of `scenes`, and `scene_recall`. A scene counts once the list shows any of its frames. Only scenes that hold a pick count.
- `hits`, `missed_picks` and `missed_scenes` by ID

`reviewed_share` is the budget over the pool. A rate with a zero denominator is null. Frames you did not put in any scene never count toward coverage. Counting reuses the shortlist measures of [`framedex.edit_eval`](evaluation.md).

## Worked example

All IDs are invented. Six frames in three scenes. `f01` and `f02` are one burst. The model rated the burst primary `f01` a keep, and `f02` carries that copied rating.

`trial.json`:

```json
{
  "format": "framedex-cull-trial-input/1",
  "budget": 3,
  "records": [
    {"id": "f01", "model_rating": "keep", "creation_time": "2026-03-14T10:00:00",
     "group": {"id": "g1", "primary": true, "kind": "burst"}},
    {"id": "f02", "model_rating": "keep", "creation_time": "2026-03-14T10:00:01",
     "group": {"id": "g1", "primary": false, "kind": "burst"}},
    {"id": "f03", "model_rating": "review", "creation_time": "2026-03-14T10:05:00"},
    {"id": "f04", "model_rating": "cull", "creation_time": "2026-03-14T10:10:00"},
    {"id": "f05", "model_rating": "review", "creation_time": "2026-03-14T10:20:00"},
    {"id": "f06", "model_rating": "keep", "creation_time": "2026-03-14T10:30:00"}
  ],
  "sharpness": {"f01": 330, "f02": 340, "f03": 90, "f04": 410, "f05": 60, "f06": 150}
}
```

`lists.json` from `prepare`:

```json
{
  "format": "framedex-cull-trial-lists/1",
  "budget": 3,
  "pool": ["f01", "f02", "f03", "f04", "f05", "f06"],
  "suggested": ["f01", "f06", "f03"],
  "sharpness": ["f04", "f02", "f01"]
}
```

`picks.json`, written by the editor and withheld until now:

```json
{
  "format": "framedex-cull-trial-picks/1",
  "scenes": {
    "s1": {"frames": ["f01", "f02"], "picks": ["f02"]},
    "s2": {"frames": ["f03", "f04"], "picks": ["f03"]},
    "s3": {"frames": ["f05", "f06"], "picks": ["f05"]}
  }
}
```

The report from `score`:

```json
{
  "format": "framedex-cull-trial-report/1",
  "budget": 3,
  "pool": 6,
  "reviewed_share": 0.5,
  "suggested": {
    "frames": 3, "exact_hits": 1, "picks": 3, "exact_recall": 0.3333,
    "scenes_covered": 3, "scenes": 3, "scene_recall": 1.0,
    "hits": ["f03"], "missed_picks": ["f02", "f05"], "missed_scenes": []
  },
  "sharpness": {
    "frames": 3, "exact_hits": 1, "picks": 3, "exact_recall": 0.3333,
    "scenes_covered": 2, "scenes": 3, "scene_recall": 0.6667,
    "hits": ["f02"], "missed_picks": ["f03", "f05"], "missed_scenes": ["s3"]
  }
}
```

`f01` is not the editor's pick, but it is the other frame of scene `s1`. It covers that scene for the suggested list without being an exact hit. The sharpness list spends two of its three frames on the same burst and misses `s3`. Both lists find one exact pick.

## Limits

- Blinding happens at the source. The tool refuses known editorial fields, but it cannot tell whether a `model_rating`, a capture time or an ID was derived from your picks. Copy model ratings from the model's own field, and assign pseudonyms without looking at the picks, for example in capture order. Ties in both lists break by ID, so pick-ordered IDs would leak.
- Sharpness must be measured on every frame. The tool trusts the numbers it is given.
- The scores count overlap with one editor's picks on one shoot. They are not a claim about photo quality, taste or which list is better in general. A small pool gives noisy rates.
- Scene coverage depends on how you drew the scenes. Frames left out of every scene never count.
- The budget counts leaders in the suggested list. Alternates stay stacked behind their leader on the contact sheet, so a reviewer who opens a stack to look at extra alternates can review more frames than the comparison budget. Count only the listed frames, or record extra alternates separately, to keep the two lists on equal terms.
- Review time and swaps are not measured here. Record them separately during the review on the contact sheet.
- `framedex.cull` itself is unchanged. Outside this tool it still reads editor ratings as before.
