# Phase 7e.1 — Brightness selection maintainability

Baseline: verified Phase 7d. Scope: `Display.getBrightness()` only, plus
regression tests. `_selectBrightness()` selects the sensor-based palette or
calls `_clockBrightness()` for the clock-based palette. The existing outer
error boundary, widget refresh condition, palette caching and exception-count
semantics remain in `getBrightness()`. The clock still uses the existing
UTC-localization expression; no timezone or scheduling policy change is made.
Sensor errors still select the day palette rather than triggering clock
fallback. Night thresholds are inclusive and take precedence over sunset.
Sensor selection works when animation is paused. No changes to temperature
sampling, hardware initialization or configuration defaults.

Complexity estimates (AST decision counting): getBrightness 18 -> 8,
_clockBrightness 8, _selectBrightness 4. Confirm with retained Radon 6.0.1.
Two added tests pass on the prior and updated source: sensor precedence and
failure, and widget refresh/failure state (including independent text and
border palette changes). Local Python 3.13.5: eight environmental tests pass;
493 application tests discovered, 489 passed, four optional Pushover skips.
Coverage: 3630 statements and 1014 branches, zero missing, 100%. Ruff and Radon
not installed locally; clevo installer runs them. No real hardware brightness,
clock, GUI or physical restart test; no performance improvement claimed.
