# CI Phase 7c — Database scanner maintainability

Baseline: exact 199-file Phase 6 candidate plus verified Phases 6a–6d and 7a–7b.

## Changes

Split `_scan_files` into metadata filtering, legacy-path reconciliation,
photo insertion and people reconciliation helpers. Preserve the public scanner
signature, file filter order, metadata/time extraction, count/progress reporting,
per-picture connection context, SQL parameters and SQL operation order.
Legacy-path regex calculation now occurs within the existing connection scope;
no connection opens earlier than after successful metadata/time validation.
The existing commit behavior is unchanged; this is not a new transaction model.
Empty eligible subject lists deliberately preserve existing people associations.
Existing rotation and visibility remain unchanged on `insert or ignore` rescans.
`_finish_scan`, missing-root checks, connection reuse, import checks and rollback
logic are untouched. Two multiline SQL strings have changed indentation only.

Estimated cyclomatic complexity (AST counting, Radon confirmation pending):

| Function | Before | After |
|---|---:|---:|
| `_scan_files` | 22 | 7 |
| `_scan_person_names` | — | 6 |
| `_resolve_legacy_scan_path` | — | 5 |
| `_sync_scan_people` | — | 5 |
| `_store_scanned_picture` | — | 3 |

## Verification

- Expanded database-processing module: 12 tests pass against original production code.
- All `test_database*.py` modules: 68 tests pass against refactored production code.
- Full Python 3.13.5 application suite: 489 tests, 485 passed, four optional Pushover skips.
- Coverage: 3,614 statements, 1,012 branches, zero missing statements or branches.
- Database module: 636 statements, 182 branches, 100% coverage.
- CI utilities: 14 tests pass.
- New tests verify subject filtering, normalization/deduplication, empty-subject
  rescan preservation, subsequent tag reconciliation, rotation/visibility
  preservation and filtering/metadata validation before opening a connection.
- Standalone comparison uses two trusted source files, temporary real SQLite
  databases, synthetic paths and mocked XMP; compares complete rows in pictures,
  people and person, plus SQL trace sequence with whitespace normalized (controlled
  fixture strings). The initial raw trace comparison differed solely in the
  indentation of the moved multiline statements; row contents matched.
- Three paired rounds of 1,000 initial inserts and 1,000 rescans per implementation:
  31,000 normalized traced SQL statements per pair, all matched. Local SQLite
  3.46.1 median initial scan 2887.080 vs 2980.977 ms; rescan 1943.263 vs 1950.075 ms.
  Timing is advisory, includes tracing and is not a real photo I/O benchmark.

Ruff and Radon are unavailable locally; use the existing clevo audit environment.
Physical photo-tree scanning, final locked-environment regression, full static
rescan and credential audit remain outstanding. No production database or private
configuration was opened during this verification.
