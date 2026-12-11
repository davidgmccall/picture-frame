# Phase 29 — Maintainability audit

Baseline: 321 tests passed in 4.351 seconds; 2,935 statements and 788 branches, all covered. No production or test changes.

## Method

Parsed non-test, non-benchmark Python files with Python AST. Ranked functions by a heuristic: one plus if/for/while/conditional-expression/exception-handler/comprehension nodes and additional Boolean operands. This is not a standardized cyclomatic complexity score. Nested functions count toward their enclosing function. Checked imported names against loaded names within each module (excluding package initializers); no candidates found. This coarse check cannot establish that all imports, attributes or local assignments are necessary.

| Function | File | Lines | Heuristic |
|---|---|---:|---:|
| getBrightness | picture-frame.py | 818–889 | 26 |
| transition | pictureframe/image_transitions.py | 36–88 | 24 |
| _scan_files | picturesDB5.py | 837–982 | 21 |
| commit | picturesDB5.py | 296–331 | 18 |
| openImage | picture-frame.py | 1351–1413 | 15 |
| filter | unbuflogger/logger.py | 38–87 | 15 |
| createCanvasImages | picture-frame.py | 542–598 | 14 |
| before_get | envconfigparser/parser.py | 31–57 | 14 |
| get_time_info | picturesDB5.py | 751–822 | 13 |
| load_config | pictureframe/configuration.py | 109–145 | 13 |

## Actionable findings and proposed order

- 29a: Inspect local assignments and attributes with scope-aware analysis; no import removals justified by initial scan. In transition(), remove stale commented random selection and examine repeated integer conversions; do not change randomness or rounding.
- 29b: getBrightness() repeats label/frame lookup and guarded configuration. Consider a small helper only if it preserves per-widget error logging and independent checks. Inspect repeated database operations before introducing abstractions.
- 29c: _scan_files() contains deeply nested name normalization. Extract a pure helper and use a set comprehension, preserving substitution order, case flags, exclusions and sorting. Separate brightness profile selection from widget updates if tests establish equivalent failure handling.
- 29d: Review transition geometry and canvas initialization assignments. Preserve collage slot ordering, anchors and partial collage handling. Avoid deleting guards merely to lower branch counts.
- 29e: commit() deliberately catches BaseException to roll back on interruption; retain rollback error chaining and SQLite lock-only retries. Review transition(): sc.update_idletasks() outside try and sc assignment inside try may mask an initial canvas access failure; test before altering.
- 29f: Review Pillow/Tk ownership and worker lifetime. Do not reintroduce collage compression. Review forecast icon refresh: getBrightness() can update forecastIcon from old bytes before new bytes comparison; preserve brightness refresh and retry semantics.
- 29g: Prefer consistent names for newly extracted private helpers; avoid broad public API renames.
- 29h: Review test fixture duplication and mock assertions, retaining headless operation and actual SQLite tests.
- 29i: Full coverage, sequential CPU/memory/stability benchmarks and synchronization repetitions.

## Constraints

No new dependencies, coverage exclusions, or speculative rewrites. Complexity is a prioritization signal, not evidence of defects. No live GUI or hardware testing in this audit. Preserve --nopushover and the existing test runner. Benchmarks not rerun because code is unchanged.
