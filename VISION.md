# framedex vision

This page describes where we want framedex to go. It is a goal and most of it is not built yet. [ROADMAP.md](ROADMAP.md) says what is released today.

> **Framedex is a local-first creative assistant that understands everything you've ever shot and helps you turn it into something worth sharing.**

## Where we are today

framedex v0.2 turns folders and SSDs into plain-text sidecars next to the originals. For an Apple Photos library it writes the same sidecars to a separate mirror tree, never inside the library. You can filter them with `fdx-query`, roll them up with `fdx-master`, send ratings to Lightroom with `fdx-xmp` and talk to them from an MCP host with `fdx-mcp`. The [README](README.md) covers what works now.

The source tree after v0.2 also holds a first, unreleased step toward selection. `fdx-selects` ranks `fdx-query` results into an explained shortlist from metadata alone, and a small evaluator scores pickers against hand labels. Neither is in a release yet. See [ROADMAP.md](ROADMAP.md).

The sidecars stay the foundation. Everything below builds on them and keeps originals untouched.

## The example we are building toward

A photographer and filmmaker comes home with cards full of stills and clips. Months later the stills and clips are spread across several drives. They ask

> Find everything I shot during the migration in August. Pick my 20 best photographs, prepare a 45-second Reel, suggest a YouTube thumbnail and create a five-photo Instagram carousel.

Here is how we want framedex to answer, one step at a time.

1. **Read the request back.** framedex shows how it understood "the migration in August". It names the year, the drives it knows about and the files with unknown dates. If two Augusts fit, it asks which one. It tells you when a drive was never indexed, so a gap is not mistaken for "nothing there".
2. **Show one shoot on a contact sheet.** The sheet is built on your machine and grouped by scene. Bursts and RAW+JPEG pairs are stacked, with alternates one click away. Each pick says where it came from, what matched and how much was guessed.
3. **Let the editor decide.** You keep, swap, unpick, pin and undo. Your choices are saved apart from the machine's scores, so the next run never overwrites them. If a drive is unplugged, framedex shows which one before asking you to reconnect it.
4. **Review before anything leaves.** Only then does framedex offer 20 stills, a cut list for a 45-second vertical Reel, thumbnail candidates with room for a title and an ordered five-photo carousel. Each item links to its source and to its alternates. If the shoot is too thin, it says what is missing. Nothing is exported until you approve it, and nothing is ever published for you.

## Editorial direction

- **Start with one shoot.** A single shoot is small enough to check by eye, so trust is earned there before we search a whole archive.
- **Selection before finished Reels.** A shortlist the editor trusts matters more than an automatic edit. A Reel built on weak picks is not worth having.
- **Explain every pick.** Show why a frame was chosen and what it beat. Keep the alternates close.
- **The editor has the last word.** Swaps and rejections are normal. A rejected frame is only unselected for this brief, never a judgment on the photo.
- **Review before export.** Exports go to new places, only for items you chose. Originals and existing edits are never touched.

## What stays true

- Originals are never modified, moved or renamed.
- Every AI step works with a local model. Cloud backends are optional.
- The record is plain text you can read without framedex.
- Cost per file is fixed and documented.
- Review the backend before indexing. The default `cli` sends visual samples and context to Anthropic. For on-device vision, choose `--backend local` with a server running on your machine. Disable online place lookups separately with `--no-geocode`. See [privacy](README.md#privacy).
- The planned review workflow requires approval before export and never publishes for you.

## What we are not building

A standalone photo app, cloud storage, training on your private choices by default, autonomous publishing and a general chat interface are out of scope for now. We will widen the scope only when creators reuse real selections in another edit.
