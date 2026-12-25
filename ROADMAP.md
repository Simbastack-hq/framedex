# framedex roadmap

Ordered by what a user gets. No dates and no pricing. The direction is in [VISION.md](VISION.md). The acceptance checks are in the [creative assistant PRD](docs/superpowers/specs/2026-12-20-creative-assistant-prd.md). Progress on the first step is tracked in [issue #32](https://github.com/Simbastack-hq/framedex/issues/32).

Every item sits in one of four groups.

- **Released** ships in a tagged version and the [README](README.md) documents it.
- **Unreleased baseline** is built, tested and in the source tree, but no tagged version includes it yet. Its format may change before release.
- **Experiment** was tried once. It is not supported and may go away.
- **Future** is planned and not built.

## Released in v0.2

| You can | With |
|---|---|
| Index clips and stills from folders into plain-text sidecars next to the originals | `fdx` |
| Index an Apple Photos library without exporting it, with sidecars in a separate mirror tree | `fdx-photos` |
| Share one assessment across a burst or a RAW+JPEG pair | `fdx` (on by default, `--no-group` opts out) |
| Filter by rating, face cluster ID, place, keyword, lighting and language | `fdx-query` |
| See what a drive holds | `fdx-master`, `fdx-summary` |
| Send ratings and keywords to Lightroom Classic for proprietary RAW | `fdx-xmp` |
| Query, compare on a contact sheet and record your own rating from an MCP host | `fdx-mcp` |
| Run vision on your own machine | `--backend local` |

The default vision backend is still `cli`, which sends frames to Anthropic. Place lookups go online unless you pass `--no-geocode`. See [Privacy](README.md#privacy).

## Unreleased baselines in source

These are first increments of steps 1 to 3 below. None has passed the checks those steps ask for.

| You can | With | Guide |
|---|---|---|
| Turn `fdx-query --json` into a ranked, explained shortlist with alternates stacked and editor culls removed | `fdx-selects` | [docs/selects.md](docs/selects.md) |
| Score saved picker results against hand labels, including queries that should find nothing | `python -m framedex.edit_eval` | [docs/evaluation.md](docs/evaluation.md) |
| Put every reviewable photo stack of one shoot in one opt-in file that names every row left out | `python -m framedex.cull` | [docs/cull.md](docs/cull.md) |
| Review that file offline under Suggested, Second look, All and Picked, with JPEG previews you attach yourself | `tools/contact-sheet.html` | [docs/contact-sheet.md](docs/contact-sheet.md) |
| Make small upright JPEG previews of the RAW files in one folder you choose, into a new folder | `python -m framedex.cull_previews` | [docs/cull-previews.md](docs/cull-previews.md) |
| Compare suggested frames with the sharpest frames at one budget, scored later against withheld picks | `python -m framedex.cull_trial` | [docs/cull-trial.md](docs/cull-trial.md) |
| Bind a manifest to one RAW folder by hash, then preview or copy only the RAW frames you picked into a new folder for darktable. Never launches darktable. Import checked once by hand on Linux with darktable 5.8.0, one Nikon and one Sony sample | `python -m framedex.darktable` | [docs/darktable.md](docs/darktable.md) |
| Render a neutral and an optional +1 EV preview of one collected frame from a disposable copy, with an installed darktable 5.8 you name | `python -m framedex.darktable_preview` | [docs/darktable-preview.md](docs/darktable-preview.md) |
| Turn one photo folder into an offline review page with a suggested first pass and frozen lists for the trial above. `--model` adds two requests to a vision model on your own machine, which can swap photos near the cutoff | `python -m framedex.shoot` | [docs/shoot.md](docs/shoot.md) |
| Search the sidecar text of a drive that is not plugged in, and check an original by hash when it is back | `python -m framedex.catalogue` | [docs/catalogue.md](docs/catalogue.md) |

All run locally with no network, add no dependencies and leave existing commands unchanged. None uses a model, except `framedex.shoot` when you pass `--model`. The RAW preview and folder review steps need the existing `images` extra, and `exiftool` for RAW files. The darktable preview step needs darktable 5.8 already installed. `fdx-selects` and `python -m framedex.cull` rank by metadata only and cannot judge composition. Nothing picks or rejects frames for you, and the ranking can miss good frames. Each becomes released when a tagged version ships it.

## Experiments

- **Local vision on Apple silicon.** One short video through Qwen4-35B-A3B Unbound on an M1 Max with 64 GB. A single run, not a benchmark or a supported setup. The command is in the [README](README.md#local-vision-on-apple-silicon).

## Future

Trustworthy selection comes first. Finished Reels and carousels come last. Each step names what it delivers and what must hold before it counts as released.

1. **A shortlist you can check.** Review one shoot as a shortlist, swap and reject picks and keep alternates one click away. The unreleased baselines above cover the ranking, the scoring and a first review page that exports your choices apart from any score. Still to come are a check on real shoots and release in a tagged version.
2. **Less time reviewing a shoot.** Compare frames within each scene on a contact sheet. On a shoot the editor already picked, with past picks hidden, the shortlist must cover most chosen scenes while the editor reviews a small share of frames. It must beat a sharpness-only baseline of the same size and hold up on a second, new shoot. Only the editor decides it is ready.
3. **Find work on a drive that is not plugged in.** An opt-in, disposable catalogue rebuilt from the sidecars that reports its size. It must survive two drives with the same name, renames, stale files, copies and a missing original, and refuse an ambiguous relink. The unreleased `framedex.catalogue` is a first version, tested on synthetic files only.
4. **Find a moment by what was said and what happened.** Search speech and visible action together. Original words, translation, time bounds and uncertainty stay separate. Tested on Hindi, English, mixed speech, silence and music. Without timed evidence, "said this while doing that" is marked unknown.
5. **Reuse picks in Lightroom.** Opt-in metadata export that never overwrites existing edits. Masks or gradients are previewed on a shortlist only after a blind test.
6. **Open a new sequence in DaVinci Resolve.** A 30-second sequence first. Source, handles, order and audio sync are checked across nonzero timecode and mixed or variable frame rates. Existing timelines are never touched.
7. **The full creative brief.** The migration example from [VISION.md](VISION.md), with 20 stills, a 45-second vertical draft, a thumbnail suggestion and a five-photo carousel. Each item links to its source and alternates. Thin material shows a shortfall. Nothing is exported without approval and nothing is published automatically.

## Checks for every step

- Works locally. Local mode rejects any cloud-only dependency.
- The chosen backend and any downloads are shown up front.
- No automatic copies, deletion, uploads, publication or hidden model calls. No face data in a catalogue.
- Originals stay unchanged, sidecars stay portable and a photo-only install stays light.
- Tested on malformed input, missing drives, low disk space, cancellation and repeat runs, using synthetic files only.
- Passing tests and an independent review of the exact change before release. Hardware and editor support are claimed only after they are checked on the real thing.

## Before we widen the scope

Search is measured on a fixed set of real requests across several drives, including requests that should find nothing. A confident wrong answer counts against it. Results are repeated on unseen material before we claim an advantage.

## Not planned

A standalone photo app, cloud storage, training on private choices by default, pricing, autonomous publishing and a general chat interface.
