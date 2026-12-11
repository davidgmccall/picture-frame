# Phase 28 — Coverage audit

Baseline: 303 tests passed (2.824 seconds), 2963 statements, 10 missed, 808 branches, 20 partial, 99% combined coverage. All other 22 reported modules have complete coverage. Line numbers below refer to Phase 27i. No production or test changes in this audit.

## picture-frame.py

| Lines / arc | Assessment | Proposed action |
|---|---|---|
| 58–59 | Configuration failure at import | Isolated startup test with invalid configuration |
| 118, 121 | Missing log directory and temperature file | Test configuration fallbacks |
| 511→513 | Resizing returns same image object | Test small-size or original alias case; preserve ownership guard |
| 566→592, 568→592, 588→592 | Unmatched collage slot or unsupported collage size | Verify state invariants before simplifying; retain defensive behavior until proven redundant |
| 736→738 | Shutdown without GUI quit | Exercise quit_gui=False |
| 787→exit | Animation step declines paint | Test no redraw |
| 917→924 | Empty web command | Test empty message |
| 1015→1019, 1019→1022 | Inactivity resume skips animation or review | Test already animated / not in review |
| 1044→1043 | GUI dispatch continues waiting | Deterministic event-based test; avoid timing-sensitive sleeps |
| 1144→1149 | fit_size returns None | Test invalid or tiny dimensions according to helper contract |
| 1243→1245 | Anniversary selection returns no candidate | Test regular selection fallback |
| 1869 | Executable entry point | Isolated CLI smoke test, not a live GUI launch |

## picturesDB5.py

| Lines / arc | Assessment | Proposed action |
|---|---|---|
| 28–29 | Optional libxmp import failure | Isolated import test for ImportError and OSError |
| 94 | Exception reporting wrapper | Test forwarding to reporter |
| 734→exit, 737→736 | Empty directory argument / nonmatching file | Test real temporary directory and empty input |
| 745→748 | Multiple XMP entries for one key | Test debug output with multiple entries |
| 902 | Scanner progress at 1000 files | Test threshold with synthetic scan, avoid real metadata workload |
| 1135 | Executable entry point | Isolated CLI smoke test without scanning real files |

## Plan

28a: review collage invariants and genuinely redundant branches; do not remove safeguards just to raise coverage.
28b: exception reporting and startup failures.
28c: scanner filtering, progress and metadata diagnostics.
28d: rendering and animation boundaries.
28e: GUI dispatch and worker selection fallback.
28f: optional dependency failures.
28g: configuration fallbacks.
28h: entry points and remaining defensive paths.
28i: final regression and coverage evaluation.

The coverage percentage is rounded. Prefer meaningful behavior tests to coverage exclusions or artificial execution. Headless testing does not establish live GUI or hardware behavior.
