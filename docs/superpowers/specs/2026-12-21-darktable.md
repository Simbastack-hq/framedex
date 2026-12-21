# Verified photo picks for darktable

A photographer chooses a frame from a burst, moves a removable drive, and wants to develop just that frame. Never resolve a decision by approximate name, timestamp or volume label. Preserve the original, the camera preview, foreign edits, and the editor's existing library. This is experimental source code. It makes no claim of improved taste.

## Contract

1. Before reviewing, bind an existing whole-shoot fdx-cull version 1 manifest to one explicitly supplied local source folder. Support exact single-folder names or exact absolute paths in that folder. Hash the bytes of every regular eligible RAW from the caller-selected folder represented by the manifest, without following links or trusting paths from JSON. Record the verified identities in a new copy of the manifest. Report omissions. Match the existing offline browser's canonical fingerprint. No writes beside source files. Refuse ambiguous matches, unavailable sources and incomplete verification.
2. After review, accept only a matching non-demo v2 decisions export and the bound manifest. Use just explicitly picked chosen frames including swapped alternates. A flag is not a pick. No implicit selection of a RAW on behalf of a JPEG. Check every decision against its stack and confirm source identity again. A dry run is the default. Preview the bytes, omissions and selected count before any copy.
3. An explicit collection action may create a new, opt-in, space-limited folder outside the originals with only selected RAWs and compatible XMP metadata for first import. No writes to a live catalogue, no sidecar sync back. Keep an auditable mapping and never replace user files. Fail closed on missing, changed, conflicting or ambiguous input, interruption or insufficient space.
4. Optional second look on a small, verified selection. Isolate darktable from the user's catalogue and configuration. Show the source and a neutral development and permit a bounded exposure adjustment where supported. No model, network, engine installation or persistent edits. Never attach a generated edit automatically. Measure whether the photographer actually recovers a frame before recommending any rendering defaults.

## Verification

Use synthetic files for tests. Cross-check the browser export, reject malformed inputs and wrong drives, check disk limits and compare originals and existing edits before and after success and failure. Keep external binaries optional. Mark untested devices, camera support and creative outcomes clearly.
