---
name: framedex
description: "Build a portable knowledge base of your video and photo archive across multiple SSDs or directly from an Apple Photos library. For each clip: GPS + reverse-geocoded place, speaker-diarized multi-lingual transcript with English translation, face detection + embeddings for later named-person queries, Claude/Gemma structured assessment (keep/review/cull rating + technical quality + lighting + time of day + dominant colors + audio quality + people count + keywords + notable timestamps), and prose scene description. Writes plain-text sidecars next to originals (or to a mirror tree for Photos libraries — never inside the .photoslibrary bundle) + persistent face DB. Photos-library mode also threads through albums, named persons, and keywords from the Photos database. Non-destructive, idempotent, resumable. Use whenever you want to: index videos, tag footage, organize a drive, build the video knowledge base, transcribe audio, describe clips, rate clips, find clips by location/lighting/person/keyword, generate folder summaries, identify duplicates or cull pile, index the Apple Photos library directly. Trigger phrases: 'index this drive', 'tag my videos', 'index my Photos library', 'index Apple Photos videos', 'what's on this SSD', 'rate these clips', 'find me clips of X', 'what should I cull', 'build the video knowledge base'."
---

# framedex — Video and Photo Archive Knowledge Base

Cross-project, cross-drive. An entire video and photo archive turned into a portable plain-text knowledge base + queryable face DB.

Direction, still a goal and not built yet.

**Framedex is a local-first creative assistant that understands everything you've ever shot and helps you turn it into something worth sharing.**

Released v0.2 indexes, rolls up and filters. It does not cut Reels or export carousels, and no release picks shortlists. When asked for those, say so plainly.

A source install after v0.2 also has unreleased experiments, tracked in https://github.com/Simbastack-hq/framedex/issues/32.

- `fdx-selects` reads `fdx-query --json` on stdin and returns a ranked, explained shortlist of photos and clips. It ranks by editor and model ratings, filters by recorded month and keyword, stacks bursts and RAW+JPEG pairs and never surfaces an editor cull. It reads metadata only and cannot judge composition. Guide in `docs/selects.md`.
- `python -m framedex.edit_eval` scores saved picker results against hand labels. Guide in `docs/evaluation.md`.
- Opt-in whole-shoot review. `python -m framedex.cull --photos 100 < records.json > shoot.json` reads unfiltered `fdx-query --json` records and lists every reviewable photo stack plus every row left out (`docs/cull.md`). The person opens `tools/contact-sheet.html`, loads `shoot.json` and reviews under Suggested, Second look, All and Picked (`docs/contact-sheet.md`). The page never opens paths. JPEG previews are attached by hand. For RAW files, `python -m framedex.cull_previews <folder> --output <new folder>` writes small upright previews named like `IMG_0412.CR3.jpg` from that one folder only (`docs/cull-previews.md`). Run it only on a folder the person names.
- Opt-in review of one photo folder without indexing. `python -m framedex.shoot <folder> --output <new folder>` writes `index.html`, which the person opens from disk (`docs/shoot.md`). Run it only on a folder the person names. Suggestions come from sharpness and visual variety and do not know their taste. Add `--model NAME` only when the person asks and names a vision model already running on this machine. It sends at most 8 small previews from around the cutoff in two requests to `127.0.0.1`, can change which photos are suggested and stops without a page if the model fails. The output folder holds private paths and pictures. Don't upload it or read picks into a new ranking.
- Opt-in offline search. `python -m framedex.catalogue refresh <folder> --db <file> --label <name>` copies sidecar text from a folder the person names, then `search` works with the drive unplugged (`docs/catalogue.md`). Report a match as simultaneous only when it says `timed`. Only `verify` with result `verified` confirms an original. If a refresh is refused, show the reason and let the person decide on `--confirm-identity`.
- Opt-in verified picks for darktable. `python -m framedex.darktable bind shoot.json --source <folder> --out shoot.bound.json` before review, then `collect shoot.bound.json <decisions.json> --source <folder>` previews the RAW frames the person picked and copies nothing. Add `--export <new folder>` only when the person asks for the copy (`docs/darktable.md`). It never renders, edits or launches darktable; the person imports the folder. For real records, run `fdx-query` on the shoot folder and pass that same folder as `--source`. Contact sheet previews match by file name only, so have the person check the `files` names in the preview against the originals before import. Import was checked once by hand (Linux, darktable 5.8.0, one Nikon NEF and one Sony ARW, three stars); claim nothing about tags, other cameras, macOS or existing libraries. Optional `python -m framedex.darktable_preview` renders a neutral and an optional +1 EV preview of one collected frame from a disposable copy with an installed darktable 5.8 the person names; see `docs/darktable-preview.md`.

```bash
fdx-query /Volumes/SSD-2024 --json | fdx-selects --month 2024-08 --keyword migration
```

Present `fdx-selects` and `framedex.cull` output as a starting point for review, never a final pick. Nothing is picked or rejected for the person. Neither judges artistic quality and both can miss good frames. Explain each candidate from its `evidence`, show alternates on the `fdx-mcp` contact sheet and leave the decision to the person. If the command is missing, the install predates it, so fall back to `fdx-query` and the contact sheet. See `VISION.md` and `ROADMAP.md`.

## Per-clip pipeline

1. `ffprobe` — metadata
2. `exiftool` — GPS lat/lon/altitude (iPhone, DJI, drone all supported)
3. Nominatim — reverse-geocoded place name (rate-limited 1/sec, free, no key)
4. `ffmpeg` — 5 content-diverse JPEG frames @ 1920px max (most mutually different, sharpest moments from a thumbnail pool; `--frame-sampling even` for legacy even spacing)
5. `ffmpeg` — audio extraction → WhisperX transcribe + diarization + alignment
6. WhisperX translate-mode — English translation for non-English clips
7. `insightface` (RetinaFace + ArcFace) — face detection + 512-dim embeddings on the same frames
8. Vision model (Claude Haiku/Sonnet via Max CLI / API, OR local Gemma via LM Studio) → structured YAML + prose description in one call
9. Write `[filename].description.md` sidecar + insert face rows into `~/.framedex/faces.db`

## Output schema

Each sidecar's YAML frontmatter:

```yaml
file: IMG_4827.mov
path: /Volumes/SSD-2024/...
parent_folder: drone
duration_seconds: 12.3
resolution: 3840x2160
codec: hvc1
size_bytes: 245678912
creation_time: 2024-08-14T07:23:11Z
location:
  lat: 37.7456
  lon: -119.5936
  altitude_m: 1842.5
  place: "Yosemite Valley, Mariposa County, USA"
language_detected: es
speaker_count: 2
rating: keep                  # keep | review | cull
cull_reason: ""
technical:
  focus: sharp                # sharp | acceptable | soft
  exposure: strong            # strong | adequate | poor | clipped
  stability: smooth           # smooth | handheld | jittery
  motion_blur: clean          # clean | some | heavy
lighting: golden_hour
time_of_day: golden_hour
dominant_color_palette: "warm dusk: amber, ochre, dusty olive"
dominant_colors: [amber, ochre, olive, sky-blue]
audio_quality: clean_speech
people_count: 3               # vision model's estimate
keywords: [drone, landscape, construction, golden-hour, wide-shot, speech, workers]
notable_timestamp: ""         # MM:SS of peak moment if clip ≥ 30s
faces:                        # from insightface, separate from people_count
  - cluster_id: tmp_a3f78c    # temporary until fdx-faces labels it 'alex' / 'sam' / etc
    frame_time: 1.2
    bbox: [120, 80, 180, 240]
    detection_quality: high
face_count: 2
indexed_at: 2026-05-17T14:32:01
```

When indexed via `fdx-photos`, the sidecar also carries Photos-side fields:

```yaml
original_filename: IMG_4827.MOV     # user-meaningful camera filename
photos_uuid: ABCD1234-EF56-7890-ABCD-1234567890AB
photos_persons: [Mom, Dad]          # from Photos' face recognition labels
photos_albums: [Yosemite 2024]      # Photos album membership
photos_keywords: [sunset]           # tags added in the Photos UI
photos_edited: true                 # only when Photos has edits on the clip
```

Body follows: `## Description` (Scene/Subjects/Action/Mood/Shot type/Use cases prose), `## Transcript` (with speaker labels if diarized), `## English translation` (if applicable).

## Three vision backends

| Backend | Quality | Speed | Cost | Privacy |
|---|---|---|---|---|
| `cli` (default) | Claude Haiku/Sonnet via Max | ~10-30s per clip | $0 (Max subscription) | Cloud (video samples and transcript snippets, or photo previews, sent to Anthropic) |
| `api` | Claude Haiku/Sonnet via API | ~2-3s per clip | ~$0.002 (Haiku) / ~$0.008 (Sonnet) per clip | Cloud (video samples and transcript snippets, or photo previews, sent to Anthropic) |
| `local` | Local model via LM Studio (Gemma 4, Qwen2-VL, etc.) | ~3-90s depending on model | $0 | Sent to `--local-base-url`. On-device only when that server runs on this machine |

`--vision-model haiku|sonnet` picks Claude model for `cli`/`api`. `--local-model NAME` picks LM Studio model. The script auto-strips `ANTHROPIC_API_KEY` from `claude -p` subprocess env so CLI mode hits Max OAuth even if API key is set globally.

## Face detection

Always on by default. `~/.framedex/faces.db` is the single shared face database across all drives. Per-clip embeddings stored as 512 float32 vectors + bbox + detection score. Temporary cluster IDs (`tmp_<hash>`) get replaced with real names by the (not-yet-built) `fdx-faces` clustering tool — that tool will be a follow-up that doesn't require re-running the indexing pass, because all embeddings are captured here.

Skip with `--no-faces` if you don't want face data.

## Companion scripts / aliases

| Alias | Script | Purpose |
|---|---|---|
| `fdx` | `framedex.index_videos` | Main indexer for folder trees — videos and still photos (`--media images\|videos\|all`) |
| `fdx-photos` | `framedex.photos_indexer` | Index videos and stills directly from an Apple Photos library (macOS, requires `[photos]` extra) |
| `fdx-summary` | `framedex.trip_summary` | Recursive folder summaries (`_folder-summary.md` in each ≥5-clip folder) |
| `fdx-master` | `framedex.master_index` | Drive-level `_INDEX.md` + `_INDEX.json` |
| `fdx-query` | `framedex.query` | Filter sidecars by metadata (rating, lighting, person, keyword, etc.) |
| `fdx-xmp` | `framedex.xmp_export` | Export ratings/keywords to Lightroom via `.xmp` sidecars (proprietary RAW; regenerable, non-destructive) |
| `fdx-mcp` | `framedex.mcp_server` | Serve indexed roots as MCP tools over stdio (`[mcp]` extra): query_media, read_sidecar, archive_overview, contact_sheet, set_user_rating |
| `fdx-selects` | `framedex.selects` | Experimental, unreleased. Explained shortlist from `fdx-query --json` (`docs/selects.md`) |

## Set up once

```bash
cd ~/.claude/skills/framedex

# Install Python deps (editable — changes take effect immediately). Media support
# is split into extras so a photo-only setup never pulls torch:
uv pip install -e '.[all]'        # video + photos + Apple Photos (everything)
# uv pip install -e '.[video]'    # video only (whisperx/torch)
# uv pip install -e '.[images]'   # still photos only (Pillow + pillow-heif)
# uv pip install -e '.[photos]'   # Apple Photos library (macOS, osxphotos)

# Verify system binaries + pre-download models
python3 scripts/setup.py

# HF token for pyannote diarization (one-time)
# Accept terms on https://huggingface.co/pyannote/speaker-diarization-3.1
# and https://huggingface.co/pyannote/segmentation-3.0 first
export HF_TOKEN=hf_...

# Only if using --backend api:
# export ANTHROPIC_API_KEY=sk-ant-...

# Commands are now on PATH after editable install:
#   fdx, fdx-photos, fdx-summary, fdx-master, fdx-query
```

## Common run patterns

```bash
# Test 5 clips first — always
fdx /Volumes/SSD-2024 --max-files 5

# Full drive on default (Max CLI + Haiku)
fdx /Volumes/SSD-2024

# Higher accuracy via Max — slower, $0
fdx /Volumes/SSD-2024 --vision-model sonnet

# Local vision model (Gemma, Qwen and others). Frames stay on this machine only
# when the server at --local-base-url (default localhost:1234) runs here.
# Place lookups still go online unless you add --no-geocode
fdx /Volumes/SSD-2024 --backend local

# Skip movies (default cuts at 30 min)
fdx /Volumes/SSD-2024 --max-duration 30

# Re-process everything with new model
fdx /Volumes/SSD-2024 --force --vision-model sonnet

# After indexing: per-folder summaries
fdx-summary /Volumes/SSD-2024

# Drive overview
fdx-master /Volumes/SSD-2024

# Query examples
fdx-query /Volumes/SSD-2024 --rating keep --time-of-day golden_hour
fdx-query /Volumes/SSD-2024 --rating cull              # cull pile
fdx-query /Volumes/SSD-2024 --place-contains California --language es
fdx-query /Volumes/SSD-2024 --keyword drone --keyword landscape
fdx-query /Volumes/SSD-2024 --stability smooth --people-count 0
fdx-query /Volumes/SSD-2024 --rating keep --json | jq '.[] | .path'
```

### Still photos (`fdx --media`)

`fdx` indexes still photos (RAW / JPEG / HEIC) through the same pipeline as
video, minus the audio half, plus an EXIF camera block. One command handles
mixed photo + video folders.

```bash
# Mixed drive — photos and clips both, one corpus
fdx /Volumes/SSD-photos --max-files 5
fdx /Volumes/SSD-photos

# Scope a run to one media type
fdx /Volumes/SSD-photos --media images          # stills only (no whisper stack)
fdx /Volumes/SSD-photos --media videos          # clips only

# Query just the photos
fdx-query /Volumes/SSD-photos --media images --place-contains Mara --keyword giraffe
```

Photo sidecars mirror the video schema with the audio/motion fields removed and
a camera block added:

```yaml
file: DSC_4827.RAF
media_type: image
dimensions: 7728x5152
camera: {make: FUJIFILM, model: X-T5, lens: "XF16-80mmF4", focal_length: "80.0 mm", aperture: 4.0, shutter: "1/1000", iso: 400}
location: {lat: -1.40, lon: 35.01, place: "Maasai Mara National Reserve, Narok County, Kenya"}
rating: keep                # keep | review | cull
technical: {focus: sharp, exposure: strong, composition: strong}
lighting: golden_hour
time_of_day: golden_hour
scene_type: wildlife        # wildlife | landscape | portrait | street | architecture | ...
keywords: [giraffe, waterhole, drinking, savanna]
```

RAW is read from the embedded full-res JPEG preview (no libraw). Requires the
`[images]` extra (`Pillow` + `pillow-heif`); video indexing needs `[video]`.

**Bursts + RAW/JPEG pairs (folder mode, on by default).** Before the per-file
loop, `fdx` pairs a RAW with its same-stem camera JPEG (RAW = primary, JPEG =
preview source) and chains at least 3 frames in one folder with matching camera
make/model and gaps of at most 2s into a burst (separate shots taken that
quickly join it). Each group shares one assessment: one vision call on the
primary (highest local Laplacian sharpness score, no model choice); every
alternate gets a stub sidecar that copies the primary's assessment fields (not
faces; an empty face list means "not checked") and carries a `group:` block
(`kind`, `id`, `primary`, `primary_file` or `members`, `sharpness`). A group is
done only when every member's sidecar belongs to it (or every member's sidecar
predates grouping: legacy per-file assessments stay valid until `--force`);
incomplete or changed groups are reprocessed together (repeating that group's
call). Vision calls per
run = groups + ungrouped files.

```bash
fdx /Volumes/SSD-photos --media images --dry-run      # shows [burst: 12 files -> 1 vision call] items
fdx /Volumes/SSD-photos --media images --no-group     # no grouping this run (existing sidecars still skipped)
fdx /Volumes/SSD-photos --media images --force --no-group   # re-index a grouped folder individually
fdx-query /Volumes/SSD-photos --rating keep --primary-only   # hide alternates
```

`fdx-master` counts ratings/keywords/faces/cull list over primaries only;
`fdx-xmp` tags members `burst-primary` / `burst-alternate`. `fdx-photos`
accepts `--no-group` for parity but does not group yet. Thresholds:
`docs/tuning.md`.

### Talk to the archive from an MCP host (`fdx-mcp`)

```bash
uv pip install -e '.[mcp]'                       # MCP SDK + Pillow
fdx-mcp /Volumes/SSD-2024                        # roots fdx has indexed; --read-only drops the setter
claude mcp add framedex -- $(which fdx-mcp) /Volumes/SSD-2024
```

Tools: `list_roots`, `query_media` (a subset of fdx-query's metadata filters
+ `folder` + `offset`/`limit`; not semantic search), `read_sidecar`,
`archive_overview` (`_INDEX.md` snapshot), `contact_sheet` (1-20 files on
disk → one numbered grid image + legend; needs a vision-capable model),
`set_user_rating` (writes `user_rating`/`user_note`/`user_rated_at` into the
sidecar; the indexer's `rating` stays; wins in fdx-query/fdx-master/fdx-xmp).
fdx-mcp makes no model calls; host inference may cost tokens/images, and
results (thumbnails, paths, GPS, names, notes, transcripts) go wherever the
host sends them. Same tools from Claude Desktop / LM Studio via their
`mcpServers` config; see `docs/mcp.md`.

### Apple Photos library

If the library is local on disk (no iCloud, or iCloud without Optimize Storage),
this is one command — no flags, no permission prompts:

```bash
fdx-photos
```

The full menu:

```bash
# Quick sanity check before starting — how many videos are local vs iCloud-only
.venv/bin/python scripts/diagnose_photos.py

# Smoke-test on 5 clips first
fdx-photos --max-files 5

# Full library (default: ~/Pictures/Photos Library.photoslibrary → ~/framedex-photos/)
fdx-photos

# Filter by Photos-side metadata (repeatable, OR-combined within a flag)
fdx-photos --album "Yosemite 2024" --since 2024-01-01
fdx-photos --person "Mom" --keyword sunset

# Custom mirror output (must be OUTSIDE the .photoslibrary bundle)
fdx-photos --output ~/Documents/photos-kb

# Re-process a single problem clip by UUID
fdx-photos --uuid ABCD1234-EF56-7890-ABCD-1234567890AB --force

# Only if Optimize Mac Storage is on AND you want per-clip iCloud downloads
# (needs Photos permission for the terminal in System Settings → Privacy & Security)
fdx-photos --download

# After indexing, fdx-query / fdx-summary / fdx-master work on the mirror
fdx-query ~/framedex-photos --rating keep --person "Mom"
fdx-master ~/framedex-photos
```

## Optional folder context

Drop `.video-context.md` at the root of any scan target with a paragraph describing what's on that drive ("construction site, 2023-2026", "family travel, 2024", etc). The vision prompt prepends it for context-aware descriptions.

## Privacy

| Component | Local or cloud? |
|---|---|
| ffmpeg / exiftool / Whisper / pyannote / insightface | Local |
| Nominatim reverse geocoding | Sends lat/lon (not video). Skip with `--no-geocode`. |
| Vision (`--backend cli`/`api`) | Sent to Anthropic. Per clip, 5 frames plus transcript and translation snippets. Per photo or group, one preview. Both with GPS and place name. Clips also send any `.video-context.md` text. |
| Vision (`--backend local`) | The same material goes to `--local-base-url`. It stays on this machine only when that server runs here. Geocoding and model downloads are separate and can still use the network. |
| Face DB (`~/.framedex/faces.db`) | Local only, never uploaded. Back up the file manually if you care. |

## Multiple SSDs

Run on each drive separately. Sidecars travel with the data; the face DB is centralized at `~/.framedex/faces.db` so cross-drive person queries work.

## Known limitations (v1)

- pyannote diarization degrades on heavy ambient noise (wind, music, crowd)
- WhisperX runs on CPU on Apple Silicon (CTranslate2 doesn't have M-series GPU acceleration yet; 64GB CPU is still plenty)
- `fdx-faces` (clustering + labeling tool) not built yet — face embeddings are captured but cluster IDs are temporary hashes until that tool ships
- `fdx-summary` prose is still tuned for video. Photo-aware summaries are not built yet
- `fdx-photos --download` relies on PhotoKit, which requires the parent terminal to have "Photos" access in macOS Privacy & Security. Unsigned Python (the default `.venv` install) often can't trigger the OS prompt, so the terminal may never appear in that panel. The supported workaround is to turn off "Optimize Mac Storage" in Photos → Settings → iCloud, which makes all originals local and removes the need for `--download` entirely.

## File layout

```
~/.claude/skills/framedex/
├── SKILL.md                       # this file
├── README.md
├── pyproject.toml                 # deps, ruff/mypy config, entry points
├── .pre-commit-config.yaml        # pre-commit hooks
├── .github/workflows/ci.yml       # CI (ruff + mypy)
├── scripts/
│   ├── setup.py                   # system binaries + model pre-download
│   └── diagnose_photos.py         # one-shot Photos-library state report
└── src/framedex/
    ├── __init__.py                # package init, version from pyproject.toml
    ├── index_videos.py            # main worker (fdx) — also exports
    │                              # ProcessOptions/ProcessContext/process_one_video
    │                              # so fdx-photos can reuse the per-clip pipeline
    ├── photos.py                  # Apple Photos library adapter (osxphotos)
    ├── photos_indexer.py          # Photos library indexer (fdx-photos)
    ├── face_db.py                 # face detection + SQLite face DB module
    ├── trip_summary.py            # recursive folder summaries (fdx-summary)
    ├── master_index.py            # drive-level KB (fdx-master)
    └── query.py                   # filter sidecars (fdx-query)
```
