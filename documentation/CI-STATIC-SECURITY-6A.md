# Phase 6a — Static security review

Baseline: the 199-file Phase 4–6 publication candidate, archive SHA-256 `12668d436bec357f58186b80d6727622e530aff03df62bf13ac0bfd89d33d596`. Bandit 1.9.4 report from Phase 6: 91 findings (80 low, 11 medium, zero high). This audit concerns the reported findings, not proof of absence of vulnerabilities. No new `nosec`, `noqa`, Gitleaks exceptions or production changes.

## SQL findings

All seven production B608 findings are in `picturesDB5.py` (baseline lines). `_bind_people` (528) generates only placeholders; names remain parameters. `_select_eligible_pictures` (545) selects a fixed date clause, binds cutoff/month/day and then names. `choose_older_than` (572, 577) builds a fixed shared condition and binds cutoff, names, then offset; the count and select share a transaction and parameter snapshot. `get_shown_index` (629) selects a fixed review/history condition and appends generated path placeholders. `get_num_displayed` (655, 658) uses generated exclusion placeholders; review binds paths then names, normal history binds names then paths because the history subquery comes first. Values reach `CursorWrapper.execute` as SQLite parameters. Keep existing narrow suppressions. The other two B608 findings are fixed test/benchmark query fragments.

The new test `test_literal_metacharacters_with_combined_filters` creates a real SQLite fixture with literal metacharacters in names and paths. Checks successful selection of the literal name, anniversary/offset selection, combined people/path filters in both modes, exact exclusion of matching paths, and unchanged row count. Existing negative-payload test remains. No SQL changes.

## Other reported rules

### B101 — 20 findings

Benchmark equivalence/resource assertions, not production authorization or input validation. Run benchmarks without Python optimization; assertions disappear under -O.

- `benchmarks/benchmark_frame.py`: 30, 72
- `benchmarks/benchmark_image_loading.py`: 109, 110, 112, 136, 144, 146, 192
- `benchmarks/benchmark_indexes.py`: 36, 44
- `benchmarks/benchmark_rgba_memory.py`: 85, 103, 104, 156
- `benchmarks/benchmark_rgba_resize.py`: 47, 67, 69, 70, 71

### B102 — 1 findings

Test-only AST extraction compiles selected functions from the checked-out repository. No network/user-provided code is passed to exec.

- `tests/test_frame_navigation.py`: 16

### B104 — 1 findings

Mocked health-check address fixture, not a listener. Production binding/authentication remains configurable; deployment trust boundaries still apply.

- `tests/test_web_server.py`: 150

### B105 — 3 findings

Synthetic token strings in mocked database/diagnostic tests. No real credential or live service call.

- `tests/test_database_utilities.py`: 61, 62
- `tests/test_diagnostics.py`: 22

### B106 — 3 findings

Synthetic token arguments in mocked notification/diagnostic tests. No real credential or live service call.

- `tests/test_diagnostics.py`: 18
- `tests/test_push_notifications.py`: 13, 16

### B311 — 13 findings

Seeded deterministic image data for tests/benchmarks, not cryptographic randomness.

- `benchmarks/benchmark_animation.py`: 66
- `benchmarks/benchmark_exports.py`: 72
- `benchmarks/benchmark_image_loading.py`: 83, 98
- `benchmarks/benchmark_rgba_memory.py`: 45
- `benchmarks/benchmark_rgba_resize.py`: 103, 109
- `tests/test_image_processing.py`: 101, 140, 302, 325, 336, 440

### B404 — 18 findings

Intentional subprocess imports. Import alone does not execute a command; execution sites reviewed separately.

- `benchmarks/benchmark_animation_memory.py`: 10
- `benchmarks/benchmark_deployment.py`: 6
- `benchmarks/benchmark_export_memory.py`: 12
- `benchmarks/benchmark_image_loading.py`: 11
- `benchmarks/benchmark_memory.py`: 5
- `benchmarks/benchmark_rgba_memory.py`: 11
- `ci/dependencies.py`: 10
- `deploy-webserver.py`: 14
- `documentation/prepare-release-15b.3.py`: 7
- `picture-frame.py`: 27
- `pictureframe/application_lifecycle.py`: 2, 3
- `pictureframe/source_watch.py`: 11
- `pictureframe/web_server.py`: 7
- `tests/test_application_lifecycle.py`: 3
- `tests/test_bytecode_isolation.py`: 9
- `tests/test_source_watch.py`: 6
- `tests/test_web_server.py`: 6

### B603 — 22 findings

Intentional argument-vector subprocess invocation, no shell interpolation. Trusted interpreter, PATH, local repository, configured paths and explicitly supplied benchmark options are prerequisites.

- `benchmarks/benchmark_animation_memory.py`: 289
- `benchmarks/benchmark_deployment.py`: 30
- `benchmarks/benchmark_export_memory.py`: 349
- `benchmarks/benchmark_image_loading.py`: 188
- `benchmarks/benchmark_memory.py`: 55
- `benchmarks/benchmark_rgba_memory.py`: 151
- `ci/dependencies.py`: 120, 128
- `deploy-webserver.py`: 178, 186, 225, 236
- `documentation/prepare-release-15b.3.py`: 27
- `picture-frame.py`: 1938
- `pictureframe/application_lifecycle.py`: 66
- `pictureframe/source_watch.py`: 212
- `pictureframe/web_server.py`: 25, 51, 58
- `tests/test_application_lifecycle.py`: 181
- `tests/test_bytecode_isolation.py`: 70
- `tests/test_source_watch.py`: 605

### B606 — 1 findings

Self-restart replaces process using current interpreter, absolute repository entry path and existing argv. No shell or network command.

- `picture-frame.py`: 777

### B608 — 9 findings

SQL text uses fixed fragments or generated question-mark placeholders; data supplied via SQLite bound values. Benchmark/test SQL fragments derive from fixed fixtures.

- `benchmarks/benchmark_indexes.py`: 33
- `picturesDB5.py`: 528, 545, 572, 577, 629, 655, 658
- `tests/test_frame_database.py`: 26

## Boundaries and follow-up

Subprocess review: deployment invokes Node syntax/config checks, dependency validation and `npm ci --ignore-scripts` without a shell; source monitoring performs syntax-only Node checks with `NODE_OPTIONS` removed; the web launcher calls the fixed local deployment helper and Node script; power and renice use explicit sudo argument vectors. CI subprocesses invoke the chosen interpreter and pip with fixed options. Historical release helper uses fixed Git metadata queries; retain for now, consider removing obsolete release scripts in publication review. Benchmarks and tests use explicitly selected local scripts/interpreters, fixed fixtures and argument vectors. These operations trust the local source, deployment tree, interpreter, environment and PATH. This review is not a sandbox for malicious local code, and normal Node launch inherits environment. No new confirmed vulnerability among reported findings. No broad suppression recommended. The Bandit report does not establish that unflagged code is secure.

## Verification

Local Python 3.13.5, SQLite 3.46.1, Pillow 12.3.0, coverage 7.13.3; Source Monitor from previously obtained v1.0.0 source. Both metacharacter tests pass. Full suite: 483 discovered, 479 passed, four optional Pushover skips, 3578 statements and 1008 branches at 100%. The existing `test_merge_failure_rolls_back_entire_batch` failed when run individually (and in database-only discovery) with an IntegrityError after the trigger was dropped; the same failure reproduces in the unchanged baseline, while full suite passes. Investigate independently in Phase 6b; cause not established. No changes to merge behavior in this increment. No fresh actual Bandit, locked-environment, hosted CI, JavaScript or standalone deployment regression executed here. Repeat final locked regression and secret/static scans against the updated publication candidate after corrective phases.
