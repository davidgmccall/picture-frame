# Phase 7f.6 — Display brightness widget configuration

## Scope

Consolidate the duplicated widget configuration and exception reporting in
`Display._updateBrightnessWidgets` into `Display._configureBrightnessWidget`.
The existing label/frame name matching, attribute lookup, truth-value check,
configuration arguments, insertion order, and per-widget exception handling
are retained. A widget whose name matches both rules still receives both
updates in the original order. No icon, sensor, configuration, or animation
policy is changed. No new shared mutable state or production dependencies.

## Tests

Add a regression covering a dual-purpose widget, a failed first update,
subsequent updates, absent widgets and unrelated widgets. Existing environment
tests exercise solar icons and the brightness state and failure policy.

The optional offline Pushover integration suite now identifies both supported
source versions in its skip message and fixes its clock to avoid hour/month
rollover during duplicate suppression. The verification bundle contains the
unmodified GitHub `davidgmccall/pushover` v1.1.0 `pushover.py` and MIT license,
for testing only. The Git blob IDs are checked before use. No credentials,
network notifications, or dependency installation are needed for these tests.
The Pushover source and license are not installed into Picture Frame.

## Gates

Preserve exact Phase 7f.5 candidate checksums and architecture inventory,
no static import cycles, unchanged dependency edges, Ruff, A/B complexity
for changed methods, all other method/function complexity scores unchanged,
100% Python statement/branch coverage, independent deployment coverage,
deployment/rollback tests, JavaScript coverage and dependency locks.

Local: all 11 environment tests passed, with no missing statements or branch
arcs in the two affected production methods; 4 offline Pushover v1.1.0 tests
and 39 SourceMonitor tests passed. The sandbox full suite reached its timeout
without a reported failure; full target regression and static checks remain
mandatory. The CI lock check uses isolated CPython 3.13 as in the corrected
7f.5 verifier; application tests use the frame's existing Python.
