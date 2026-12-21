# Framedex creative assistant · product requirements

20 December 2026 · Approved direction, proposed checks for each milestone

**Framedex is a local-first creative assistant that understands everything you've ever shot and helps you turn it into something worth sharing.**

## The job

A photographer and filmmaker comes home with cards full of stills and clips. Months later the shoot spans several disconnected drives. They remember a moment better than a filename. Can they recover it, compare alternatives, make a selection and pick up the edit in the tools they already use?

> Find everything I shot during the migration in August. Pick my 20 best photographs, prepare a 45-second Reel, suggest a YouTube thumbnail and create a five-photo Instagram carousel.

This is an acceptance scenario for the whole project. The first increment is a reproducible shortlist from existing records. The editor can reject every suggestion. “Best” depends on the brief and the person.

## How the interaction should work

1. Ask for a shoot in ordinary language or apply explicit filters. Show the interpretation, year, available drives and unknown dates. When two years fit, offer a choice. Distinguish unknown and incomplete coverage from a confident miss.
2. Show a local contact sheet grouped by scene. Stack burst frames and pairs, keep alternates accessible and label copied descriptions. Show where each result came from, what matched and how much is inferred. A clock discrepancy must be correctable. A matching word in one scene cannot establish simultaneous action and dialogue elsewhere.
3. Let the editor keep, replace, unpick, pin and undo. Save their decisions separately from machine scores. Show the source drive list before asking for a reconnect. Verify identities when a drive returns.
4. Offer a reviewable cut list, stills collection, thumbnail candidates and an ordered carousel. Explain gaps when a request exceeds the usable material. Export only chosen items to new destinations. Never publish automatically.

## First increment · read-only baseline

Include two independent tools. Both run locally without networking or a model. Keep all existing commands compatible and add no dependencies.

- **Selects.** Accept the JSON array from `fdx-query --json` through stdin. Produce a deterministic, reviewable JSON shortlist of photographs and clips, optionally limited by capture month and keyword. Explain each choice, preserve the identifier and distinguish an explicit editor choice from a model suggestion. Group IDs can repeat in different folders. Collapse known alternates, suppress human culls and never invent a primary or timestamp. Surface omissions. Show fewer candidates when the material runs out. Do not open paths in the data. The first output is metadata only. It cannot judge a composition.
- **Evaluation.** Compare pseudonymous expected and returned shot IDs with optional time intervals. Report positive top-five hits and confident false matches on negative queries separately. Exact frame recovery and scene coverage for a shortlist are separate measures. Handle empty sets, duplicates, invalid intervals and incomplete submissions explicitly. Include a reproducible synthetic example. Keep labels away from the retrieval code. Use a fixed baseline before tuning any picker.

## Follow-on requirements

| Area | User outcome | Acceptance check |
|---|---|---|
| Drive catalogue | Find stills and video while disconnected | Use an opt-in, disposable, size-reported catalogue built from the portable text records. Purge one drive and rebuild. Test two drives sharing a name, rename, stale files, copies, exclusions and a missing original. Refuse ambiguous relinks. |
| Speech and action | Find a moment by speech and visible action | Store original words, estimated source language, English translation, time bounds, provenance and uncertainty separately. Test Hindi, English, switching languages, silence and music. For a required overlap, reject disjoint intervals. Mark co-occurrence unknown without timed evidence. |
| Personal selection | Spend less time reviewing a shoot | Compare frames within each scene using contact sheets. Preserve alternate poses, sharpness and editor corrections. Hide prior edits and ratings during evaluation. Rejection means unselected for this brief. |
| Resolve | Open a new editable sequence | Prove a 30-second sequence first. Verify source identity, handles, order, endpoints and audio sync across nonzero timecode, mixed rates and variable frame rates. Flag unsupported sources. Never touch existing timelines. |
| Photography | Reuse picks in Lightroom | Export opt-in metadata where supported. Protect existing edits. Preview reversible subject masks and gradients on a shortlist only after a blind test. |
| Creative brief | Deliver the full migration example | With sufficient inputs produce 20 distinct photo choices, a 45-second vertical draft within one frame, a landscape thumbnail suggestion with room for a title, and five ordered portrait crops. Each item links to its source and replacement. With too few inputs show the shortfall. Require approval before any export. |

## Evidence before expansion

- Pilot ten requests on 30 approved assets, then freeze 20 positives and five genuine misses across three approved drives. Record hits by correct asset and moment, elapsed time to the first playable choice including reconnect, cold indexing time, disk use and failures. Aim for 16/20 in the top five and no confident wrong answers on the five misses. Compare the same work with the current workflow and an alternative editor tool. Repeat on unseen material before claiming an advantage.
- For a previously edited shoot with at least 20 picks, hide all prior outcomes. Compare the shortlist with a sharpness baseline at equal size. Target 90% of the editor’s chosen scenes while reviewing at most 20% of frames and halving active review time. Record exact frames, swaps and missed scenes separately. Repeat on a new shoot. Only the human editor can judge readiness.
- Compare lightweight sampling and optional deeper passes on a fixed synthetic suite and a separate private evaluation. Log model, sampler version, marginal quality, time and bytes. Changes in model or sampling invalidate only affected analysis. Account for every outcome in a 500-asset interruption and recovery test before broad rollout.

## Trust and release

The new workflow must work locally. Existing indexing options may send frames to a provider and coordinates to a geocoder. Make the selected backend and any downloads clear. Reject a cloud-only dependency in local mode. New device roots require opt-in. No automatic media copies, deletion, uploads, identity inference, face data in the catalogue, publication or hidden model calls. No personal test media, full paths, transcripts or annotations in shared examples or logs. An export of query results can itself contain private data.

Keep existing Markdown portable, originals unchanged and a photo-only install lightweight. Expose storage limits, a purge action, model cost estimates and explicit opt-in for previews. Test malformed inputs, missing drives, low disk space, cancellation and repeat runs. Use synthetic fixtures on shared machines. Require passing tests, independent review of the exact diff and fresh release review. Verify actual hardware and editor integrations separately before claiming support.

## Deliberate limits

One archive and two editing workflows. Defer a standalone photo app, cloud storage, training on private choices by default, pricing, autonomous publishing and a general chat interface. The product earns a larger scope when creators reuse actual selections in another edit.
