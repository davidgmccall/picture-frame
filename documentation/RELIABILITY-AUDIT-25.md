# Phase 25 — Reliability audit

Baseline: 281 tests passed in 2.856 seconds; coverage 2913 statements, 10 missed, 780 branches, 20 partial, 99% rounded. No production changes.

## Findings and proposed work

- 25a (high): `Display.openImage` returns False for missing files and catches decode errors, but ownership after rotation and before insertion needs explicit failure-path tests. Background/status failures after insertion can report failure despite changed display state. Test corrupt files and failed insertion before changing behavior.
- 25b (high): `_finish_scan` deletes people and pictures using separate execute calls; inspect atomicity and protect against an unavailable photo directory being mistaken for mass deletion. `Connection.commit` already rolls back and retries lock contention; test cancellation and bounded retry behavior.
- 25c (high): `getNextImage` waits for the image worker at collage completion with no deadline other than shutdown. `determineNextImage` backs off on empty results. Test empty collections and persistent database failure before introducing a bounded wait.
- 25d (medium): `save_web_picture` publication removes cur.png before renaming cur.tmp; investigate atomic replacement. Weather and health HTTP requests already have timeouts. Web writes and shutdown notifications are synchronous; inspect blocking behavior and preserve optional service support.
- 25e (medium): review configuration range and path validation, particularly scan root and animation duration; retain existing INI compatibility.
- 25f (medium): `_stop_display` catches failures per cleanup action, but notification runs before GUI cancellation and worker joins. Verify shutdown latency with slow external services; preserve bounded joins and optional hardware behavior.
- 25g: stress repeated failure/recovery with synthetic files and temporary databases, check memory and descriptors.
- 25h: meaningful regression coverage for remaining failure paths.
- 25i: final regression and benchmarks.

These are source-inspection findings and hypotheses, not reproduced failures. Do not alter animation algorithms or reintroduce collage compression. Live GUI, hardware, external services and benchmarks were not exercised in this audit.
