# Phase 24 architectural audit

Baseline: Phase 23i archive. 274 tests passed in 2.830 seconds; 2887 statements, 13 missed, 780 branches, 23 partial, 99% coverage.

Static AST inventory: picture-frame.py 1888 lines; Display 115 directly defined methods and 102 distinct self attribute assignment targets (not a count of simultaneously live fields). picturesDB5.py 1106 lines. Largest methods: Display.__init__ 269 lines, getBrightness 92, createCanvasImages 77, openImage 55, _refreshWeather 41, _dispatchWebCommand and poll 38 each. Database main 376 lines, update_import_dbs 67, Connection._initialize_schema 59. Lengths include comments and whitespace within AST spans.

## Proposed incremental changes

| Phase | Scope | Guardrails |
|---|---|---|
| 24a | Split Display initialization into runtime state and widget construction helpers | Preserve initialization order, widget parentage, worker startup |
| 24b | Isolate collage state around forceCollage, cancelCollage, _advanceCollage | Preserve lock boundaries, rollback, forced collage behavior |
| 24c | Extract selection policy from _selectAnniversaryImage, _selectRegularImage, determineNextImage | Preserve random distribution, cancellation, query ordering |
| 24d | Clarify animation state around stepAnimation, setAnimation and transition fields | Preserve timing and GUI thread ownership |
| 24e | Consolidate image ownership around addCurrentImage, cleanAddCurrentImage, replaceCurrentImage and resizeCurrentImage | Preserve aliases, PhotoImage lifetimes and original pixels; no compression |
| 24f | Split database main scanner into traversal, per-file processing and reconciliation | Preserve connection reuse, import checks, commits and shutdown |
| 24g | Review configuration versus mutable runtime fields | Preserve INI format and defaults |
| 24h | Add targeted regression tests | Headless tests, no artificial coverage changes |
| 24i | Full regression and benchmark comparison | Verify coverage and resource stability; user checks live animation |

Prefer small explicit helper functions or focused state objects over inheritance or a large rewrite. Avoid moving methods merely to reduce line counts. Preserve current entry points and test script. No production code changed in this audit. No live GUI, hardware or performance benchmarks run in this phase.
