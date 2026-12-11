# Phase 22 — Complexity and redundancy audit

Baseline: Phase 21i. Production code unchanged. Python AST inspection counts physical function spans (including nested functions) and occurrences of if/for/while/except/conditional expressions; these are prioritization indicators, not formal cyclomatic complexity.

| Function | Lines | Decision constructs |
|---|---:|---:|
| Display.processQueue | 59 | 23 |
| Display.createCanvasImages | 72 | 19 |
| Display.getBrightness | 92 | 17 |
| Display.openImage | 51 | 11 |
| picturesDB5.main | 372 | 39 |
| update_import_dbs | 67 | 10 |
| get_time_info | 72 | 9 |

## Prioritized work

- 22a: Fix review state mismatch first: picture-frame.py uses picturesDB5.inReview at lines 911, 1014, 1494, while database queries use IN_REVIEW. Inspect fixtures and add integration tests before unifying. Simplify processQueue command dispatch while preserving reversed web rotation mapping, notification ordering, and independent stderr handling.
- 22b: Consolidate rotation normalization (preserve canonical -90, 0, 90, 180), repeated time-range menu labels, and people selection label updates. Preserve decorators and menu indices.
- 22c: Audit instance attributes with dynamic vars(self) usage in getBrightness; do not remove widget references or PhotoImage references merely because static reads are absent.
- 22d: Consolidate navigation SQL in prior/next/home/end while preserving review ordering, people filters, and 99-row history cap. Avoid changing transaction boundaries.
- 22e: Separate scanner metadata parsing from database main; preserve timestamp repair and fallback behavior with fixtures. Separate brightness palette selection from widget updates, preserving hardware fallback and exception counters.
- 22f: Review configuration ownership and repeated menu initialization; preserve INI compatibility and optional hardware dependencies.
- 22g: Audit compatibility paths with evidence before removal; retain public entry points and legacy imports until proven unused.
- 22h: Meaningful coverage gaps; no blanket exclusions.
- 22i: Final regression and benchmarks.

Validation: 256 tests passed in 2.367 seconds; 2902 statements, 25 missed, 806 branches, 31 partial, 98% coverage. GUI, hardware and benchmarks not rerun. No runtime changes in this phase.
