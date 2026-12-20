# Reviewing an entire shoot

The photographer has thousands of photographs, often several exposures per moment. A good picture may have an unusual composition or include motion blur. A computer's first pass may miss it. Minimize time to an informed choice and make every omission visible.

## Contract

Opt-in review manifest contract. Command python -m framedex.cull --photos 100 < records.json (where records.json is unfiltered fdx-query --json; stdin only). Output JSON exactly {format:"fdx-cull",version:1,input_records:N,suggested:[<primary ids in suggestion order>],gaps:[{id:string,reason:string}],sheet:{photos:[...],videos:[],summary:{...},omitted:[]}}. sheet.photos holds ALL reviewable image stacks (regardless of rating), only images; rank 1..n as in existing fdx-selects. Items same fields as fdx-selects; rating_source editor/model/none and rating also allows "cull" for earlier rejects; time creation_time valid recorded text or null; real group.kind, group.id string or null group, alternates exact string ids; evidence labels copied provenance. Each included ID occurs only once across stacks. suggested must be unique valid stack leaders only (no culls). input_records = stack count + alternate count + gaps.length. Gaps cover every nonrepresented input row separately including duplicate, missing identity, malformed/ambiguous/incomplete group, and non-image (video). For missing IDs use "#<row>". Duplicate gaps can repeat a represented id. Summary informational. Legacy fdx-selects behavior and decisions stay compatible. No filesystem/network access from JSON. 8000+ photo shoots, arbitrary input order, no temporal inference for untimed records. Manifest extension is a separate envelope so older browsers cannot misread a whole shoot as a chosen list.

## Human review

One sheet. Suggested shows the original ranking. Second look contains frames the person flagged. All lists every usable stack in recorded order and can hide picks. Picked starts empty for a new full shoot. Untimed frames come last. An optional review flag, a pin, an alternate and a selection are independent of previous scores. The editor can restore a low-rated shot, undo and reopen decisions. Omissions stay visible in the details. Preserve older shortlist files and their decisions.

A count describes only the records supplied. No claim of complete coverage of a drive, no inference about which moments matter to the editor. Loading a report must never open paths on disk. A separate explicit local preview step can read chosen files. Keep preview storage bounded, originals intact, data local and outputs disposable. No new hosted services.

## Evidence

Test order independence, gaps, model and editor rejections, RAW pairs, incomplete bursts, untrusted text, duplicate filenames, missing dates, thousands of inputs, bounded rendering, reversible choices and decisions from a different shoot. Compare with a previously edited shoot only after export tests work. Hide previous selections from ranking, record scenes missed separately from frames missed, count rescues and measure active time including the pass through unpicked shots.

