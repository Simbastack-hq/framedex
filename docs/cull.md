# Cull manifest

Experimental and unreleased. Run it from source. The format may change.

`python -m framedex.cull` turns the output of `fdx-query --json` into a whole-shoot review manifest.
Every reviewable photo stack goes on the sheet, whatever its rating.
Every other input row is named in `gaps`, so nothing disappears without a reason.
It reads only the JSON on stdin.
It never opens a path in that JSON, writes no files and makes no network or model calls.

This is the same fixed metadata baseline as [`fdx-selects`](selects.md).
It does not look at pixels, judge composition or learn your taste.

## Usage

```sh
fdx-query /Volumes/SSD-2024 --json > records.json
python -m framedex.cull --photos 100 < records.json
```

`--photos N` caps the `suggested` list. Default 20. Zero is allowed.
Pass the unfiltered query output. The manifest has no month or keyword filter.

Input rules and exit codes match `fdx-selects`. Bad JSON, repeated keys, NaN or a top-level value other than an array exit with code 2, print nothing on stdout and never repeat a path from the input.

## Output

```json
{
  "format": "fdx-cull",
  "version": 1,
  "input_records": 3,
  "suggested": ["/shoot/a.jpg"],
  "gaps": [{"id": "/shoot/clip.mov", "reason": "non_image"}],
  "sheet": {"photos": [...], "videos": [], "summary": {...}, "omitted": []}
}
```

- `sheet.photos` holds every reviewable image stack, ranked 1 to n. Items carry the same fields as `fdx-selects` photos. `rating` may also be `cull` for earlier rejects, which rank last.
- `suggested` lists stack leaders in rank order, never a rejected one.
- `gaps` names every input row that is not a stack leader or an alternate, one entry per row. Rows without a usable id are named `#<row>` by their position in the input array.
- `input_records` always equals stacks plus alternates plus gaps.
- `sheet.summary` is informational. `sheet.videos` and `sheet.omitted` are always empty.

The envelope is separate from the `fdx-selects` shortlist on purpose. A contact sheet that only knows the shortlist format refuses it instead of reading a whole shoot as a list of chosen frames.

## How rows are placed

- Repeated rows of one id keep the most cautious copy. Each extra copy is a `duplicate` gap, so the same id can appear in `gaps` and on the sheet.
- An incomplete group marker on any copy excludes every frame linked to that group, as in `fdx-selects`.
- A group needs exactly one primary. An editor `keep` on another member makes that member the leader.
  Its evidence then carries the same note as `fdx-selects`, `editor kept this non-primary frame, its assessment is copied`, because the indexer copied that frame's assessment from the primary.
- The indexer copies the primary's model rating onto every other frame of a burst or RAW+JPEG pair. When the leader is that primary and its rating is a model `cull`, the other frames carrying the same copied model `cull` stay under it as alternates. A burst of 100 then stays one stack to compare side by side, not 100 cards. The leader's evidence counts how many alternates carry the copied cull. These frames are never suggested.
- Every other rejected member gets its own stack with `rating` set to `cull`. That covers every editor `cull`, so each one stays findable. It also covers every reject under a leader with any other rating, such as an editor `keep` or an editor `cull` on the primary, and a model `cull` that older or hand-edited sidecars put under a primary rated `keep` or `review`. A rejected frame never sits under a recommended leader.
- When that rejected member is not the primary, its scene is dropped, since it describes the primary. Its evidence says the assessment came from the group primary. A model `cull` is noted as copied from the primary. An editor `cull` is noted as the editor's own choice, with the other fields copied.
- If the leader itself is rejected, the stack ranks with the rejects and is never suggested.
- An editor cull that cannot be stacked shows in `gaps` as `editor_cull`.

Gap reasons are `malformed_record`, `no_identifier`, `id_too_long`, `duplicate`, `group_incomplete`, `non_image`, `unknown_media_type`, `malformed_group`, `group_primary_missing`, `group_ambiguous`, `editor_cull`, `alternate_over_limit` and `stack_over_limit`.

## Limits

- At most 12,000 stacks. Lower ranked stacks beyond that become `stack_over_limit` gaps, alternates included.
- At most 200 alternates per stack. Extra members become `alternate_over_limit` gaps.
- Lengths count UTF-16 code units, as the browser does. An emoji counts as two.
- Ids longer than 4,096 units become `id_too_long` gaps. An id that is only whitespace is a `no_identifier` gap.
- A group id that is only whitespace or longer than 4,096 units makes the row a `malformed_group` gap. Other rows are unaffected.
- `scene` and `creation_time` longer than 8,000 units are dropped.
- A group kind that is blank or longer than 200 units is recorded as `unknown`, so evidence lines stay short.
- Untimed photos sort after timed ones in their tier, by id. No capture time is guessed.
- Videos are listed as gaps. There is no video review yet.
