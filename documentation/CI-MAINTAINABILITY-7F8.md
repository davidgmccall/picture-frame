# Phase 7f.8 — Canvas item cleanup consolidation

## Scope

Consolidate canvas-item deletion in `Display.cancelCollage()` and `Display.cleanAddCurrentImage()` using `_removeCanvasImages()`. Preserve deletion order, keep all IDs equal to the retained final ID during cancellation, continue after per-item failures, and preserve both existing debug messages. A missing retained ID still prevents other deletions. Replacement still prepares the new image successfully before removing old canvas items; rollback on preparation failure is unchanged. No PIL image lifetime, resource ownership, locking, configuration, or startup ordering changes.

## Verification

New regression covers repeated IDs, absent IDs, a missing retained ID, failed deletion followed by successful deletion, original deletion order, retained object identity, and replacement state. 114 focused application tests passed with GitHub SourceMonitor v1.0.0 source and the unchanged, hash-verified Pushover v1.1.0 fixture; 18 CI unit tests, supply-chain and dependency-lock checks passed. All three changed methods have complete focused statement and branch coverage. The local full test attempt timed out at the public-launcher bytecode isolation test. Target verification retains all tests, 100% coverage, Ruff baseline comparison, complexity, deployment and source integrity gates. No live notifications sent.
