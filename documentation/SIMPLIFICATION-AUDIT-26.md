# Phase 26 — Simplification audit

Baseline: 295 tests passed in 2.884 seconds; 2957 statements, 10 missed, 792 branches, 19 partial, 99% coverage. HTML coverage, compileall and bash syntax checks passed. No production changes.

## Findings and planned sequence

| Phase | Source evidence | Proposed action |
|---|---|---|
| 26a | picture-frame.py:836 initializes lux=-1, overwritten before use in sensor branch; picturesDB5.py:683,705 accept unused _row | Remove dead assignment; retain uniform navigation signature unless all callers can be migrated safely. Audit imports and fields across modules. |
| 26b | picture-frame.py:1486–1496 and 1502–1509 duplicate current row publication, redraw and import propagation | Extract common update sequence, preserve notification ordering. |
| 26c | picturesDB5.py:627–722 uses f-strings solely to escape literal people placeholders | Simplify literal SQL strings, preserving binding and ordering. |
| 26d | picture-frame.py:1281–1313 current/next metadata and lock boundaries | Audit duplicated state operations; retain identity check and lock boundaries. |
| 26e | picturesDB5.py:627–722 navigation queries repeat selection and ordering | Consolidate only where it reduces complexity; preserve review direction and 99-item history cap. |
| 26f | picture-frame.py:1604–1640 repeats menu state updates | Consolidate common menu configuration while preserving stop/start side effects. |
| 26g | picture-frame.py:830–921 repeats brightness/color triples and icon conversion | Consider shared helpers, preserve sensor/time fallback and image ownership. |
| 26h | tests/test_display_methods.py and test_database_utilities.py supply import helpers | Review shared fixtures and duplicated setup; retain isolation. |
| 26i | Full suite and benchmarks | Compare with this baseline. |

## Guardrails

Single-reference self attributes are not automatically unused: menuJob, sendTextJob, imageMenu and textMenu are used by pictureframe/gui_menus.py; transitionSX, transitionSY and transitionSC are used by pictureframe/image_transitions.py. Keep these. Do not remove callbacks merely because they have no direct call sites. Preserve optional hardware, notification flag, configuration, atomic thumbnail publication, database scan safeguards, worker deadlines and shutdown sequencing. Do not reintroduce collage compression. No live GUI or performance benchmark was run for this audit. Findings are candidates, not proven safe deletions.
