# CI Phase 7b — Image transition maintainability

## Scope and baseline

Based on the audited candidate and Phase 6a–6d and 7a incremental archives. The two baseline source hashes accompany this increment. No configuration, dependencies, JavaScript, public entry points, or animation geometry formulas changed.

## Refactoring

`transition()` retains the canvas access, source availability, image size access, state dispatch, idle update, and shared exception recovery. The start, grow, and slide operations are now separate private functions. `_reached_center()` expresses the directional center-crossing predicate for either axis. Start clears prior prepared state before choosing a transition. Growth continues to use previous photo dimensions for its completion decision, updates the canvas before transferring the PhotoImage reference, and releases its prepared copy upon completion. Slide does not prepare an opaque RGB copy. Existing image-processing functions, ownership rules, size thresholds, duration calculation, and cancellation/replacement behavior are unchanged. For the normal numeric Tk geometry inputs the directional predicate preserves the existing bounds checks. No new image conversions or copies are introduced.

Local AST cyclomatic complexity estimate (same result of 23 for original `transition()`):

| Function | Before | After |
|---|---:|---:|
| transition | 23 | 5 |
| _start_transition | — | 4 |
| _grow_transition | — | 4 |
| _reached_center | — | 4 |
| _slide_transition | — | 7 |

Radon confirmation pending on clevo. Existing helpers unchanged.

## Regression and benchmarks

Added two tests: `test_slide_completion_boundaries` (16 subcases covering directional crossings, zero increments and all canvas exits) and `test_growth_uses_previous_size_for_completion` (new dimensions reach the boundary, but the transition completes on the subsequent tick). Both pass against the unchanged implementation as well as the refactor. Independent transition tests: 24/24. Full Python 3.13.5 suite: 487 discovered, 483 passed, four optional Pushover skips, zero failures; 3,604 statements and 1,012 branches, all covered. Transition module: 103 statements, 32 branches, all covered. Coverage is the application scope; separate deployment-helper coverage not rerun in this increment.

Animation benchmark: Python 3.13.5, Pillow 12.3.0, simulated canvas, 640x480 source, 800x600 canvas, 12 steps, three rounds. Both versions pass all 17 small geometry checks, full-size slide/grow pixel and geometry equivalence, tick counts and source integrity. Median production timings in milliseconds per transition (independent runs, not controlled statistical comparisons):

| Case | Phase 7a | Phase 7b |
|---|---:|---:|
| Opaque slide | 0.043 | 0.032 |
| Opaque grow | 45.867 | 44.215 |
| Mixed slide | 0.035 | 0.032 |
| Mixed grow | 82.502 | 83.307 |

Memory benchmark: 128x96 source, 160x120 canvas, 12 steps, 24 measured cycles, eight warmups, one fresh process per case/method. Opaque and mixed each complete 24 cycles; churn completes/cancels/replaces/resizes six times each. All tick counts and ownership/cleanup checks pass. Production sample FD counts remain 4; thread counts remain 10 in this environment. All three production cases report net RSS growth +0.00 MiB at displayed precision. These small simulated-canvas runs do not establish physical display performance or long-term memory stability.

Ruff and Radon not installed locally. Confirm on clevo using existing Phase 6 tool environment. No physical Tk/Pi or hosted CI testing; final locked regression, complete static-analysis comparison and credential audit remain pending. No new suppressions.
