# Local shoot review and offline search

## Decisions

Build three experimental source tools. Keep the released indexer and contact sheet formats compatible. Never start a scan, fetch a model, contact the cloud, or touch an original or sidecar implicitly. Use artificial fixtures and disposable outputs. Limit work to explicitly selected folders and fail closed on ambiguity.

1. A single folder should produce an offline contact sheet with upright previews and a suggested first pass. Support JPEG, PNG and supported RAW embedded previews. Preserve every reviewable alternative, account for gaps and cap generated data. No persistent service or manifest juggling. Keep the existing manual path.
2. Score review previews for both quality and variety. Compare neighbours visually and prefer distinct moments to redundant frames. Explain the ranking, give the photographer final control, and support an optional, strictly local pair of vision passes on bounded sets. Never imply that technical scores predict personal taste. Generate independent sharpness and pseudonymous frozen trial inputs for the existing blind comparison.
3. Keep a disposable, bounded local text catalogue from explicitly chosen sidecars. Search without originals mounted. Keep per-drive identity and relative paths. Allow replacement, removal and rebuilding. Distinguish unknown timing and partial evidence from timed matches. Verify source identity before trusting a reconnected original. No implicit GPS, face data or embedded media.

## Verification

Check offline operation, drive changes, interruption, malformed inputs, duplicate names, budget limits, model failure and preserving originals. Run the existing Python and browser suites, type checks, lint and format. Measure accuracy and time only with a separate, approved, withheld shoot. No new release or change of defaults.

