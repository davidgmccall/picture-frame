# Phase 7e.3 — Display selection, scheduling and animation

## Scope and behavior

- `determineNextImage`: extract `_chooseNextImage` for random draw, anniversary-collage precedence, anniversary search and regular fallback. The draw remains unconditional, the cutoff remains three hours, selection stays outside the publication lock, the shutdown check and event clearing stay inside the lock, and retry/backoff remains unchanged.
- `poll`: extract `_pollDisplayUpdates` for redraw, current image label, runtime/worker health, weather and inactivity. The GUI and web queues, shutdown checks, exception handler and finally/rescheduling stay in the caller. The original transition logging decorator stays attached to `transition`.
- `setAnimation`: extract menu updates and status panel management. The resetTS decorator, hidden-image handling, prepared-image cleanup, web messages, brightness refresh, timer settings and paint/transition changes retain their order and existing menu guards.
- `isHomeToday`: replace nested weekday/weekend Boolean expression with explicit mutually exclusive branches; retain the anniversary override, forced-home override and inclusive/exclusive hour boundaries. Assumes ordinary datetime values, as in production. The weekday is now evaluated once, not twice.

No runtime settings, imports, database schema, thread synchronization or animation timing constants change. No lint or coverage exclusions added. The helper calls add small Python call overhead; no throughput improvement is claimed.

## Complexity (AST estimate; Radon confirmation on clevo)

| Method | Before | After |
|---|---:|---:|
| determineNextImage | 12 | 8 |
| _chooseNextImage | — | 5 |
| poll | 11 | 8 |
| _pollDisplayUpdates | — | 4 |
| setAnimation | 12 | 6 |
| _updateAnimationMenu | — | 3 |
| _updateAnimationStatusPanels | — | 5 |
| isHomeToday | 11 | 9 |

## Verification

Four added tests exercise GUI shutdown and exact polling order, anniversary collage draw/fallback and publication order, 672 weekday/hour/override combinations, and animation without a menu including the reset timestamp web message. The 57 targeted tests (33 workers, 10 controls, 14 methods) pass on both versions. Local Python 3.13.5 clean-process regression (without sandbox startup Pillow preload): 499 discovered, 495 passed, four optional Pushover skips, 0 failures, 3651 statements and 1018 branches, 100% coverage; elapsed 22.095 seconds. A 24-cycle stability smoke run: +0.01 MiB sampled net RSS, no FD/thread growth. Animation memory smoke (128x96 source, 160x120 canvas, 12 steps, 24 cycles, 8 warmup, 1 trial, sample every 6): all three native/current scenarios pass pixel-independent lifecycle/tick/source ownership gates and stable sampled FDs/threads; RSS rounded net +0.00 MiB. This is the native reference, not a comparison against Phase 7e.2. No physical display tests or dedicated scheduling throughput benchmark. Ruff/Radon unavailable locally; installer verifies on clevo. Long-running memory and final locked regression/credential audit remain outstanding.
