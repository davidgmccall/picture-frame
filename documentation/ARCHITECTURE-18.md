# Phase 18 architecture audit

Baseline: Phase 17h, 200 tests, 98% branch-aware coverage. This checkpoint changes documentation only.

| Phase | Finding and proposed work | Acceptance criteria |
|---|---|---|
| 18a | SHOW_TIME and ANIMATION_DURATION are mutated at runtime; move display-specific settings to the Display instance. | Preserve initial configuration, toggle behavior and pause/resume duration. |
| 18b | Startup globals prog, root, menus and web pipes couple helpers to the application singleton. Review ownership incrementally. | Preserve startup, CLI and web messaging behavior. |
| 18c | varLock is module-wide; imageThreadEvent and threadQuit coordinate image publication. Review lock ownership and shutdown races. | Preserve collage retry, worker cancellation and prompt shutdown. |
| 18d | poll cancels and reschedules its own callback; job, menuJob and sendTextJob track callbacks. Review cancellation and error recovery. | No duplicate callbacks or callbacks after shutdown. |
| 18e | Connection initializes schema on construction; _fetch opens a Connection under the database lock. Review lifecycle and import/export side effects before optimizing. Also parameterize PEOPLE filtering, which currently interpolates names into SQL. | Preserve transaction behavior and selection order; test names containing quotes. |
| 18f | Weather refresh writes /tmp/weather.png and reopens it; review in-memory decoding and image ownership. | Preserve icon brightness, cached icon file and Tk image lifetime. |
| 18g | poll combines scheduling, weather refresh, animation and idle handling; extract cohesive operations. | Preserve timing and failure recovery. |
| 18h | Review compatibility paths against supported Python versions and external envConfigParser. | No removal without evidence and regression tests. |
| 18i | Measure query and GUI update costs before optimizing. | Report measurements rather than assumed speedups. |
| 18j | Full regression, coverage and packaging review. | No new exclusions; retain test script and --nopushover. |

Do not redesign collage state or introduce persistent database connections without targeted tests. Live GUI, production database and Python 3.14 checks remain local validation tasks.

## Phase 18h compatibility review

- Retain external EnvConfigParser typed values, defaults and environment expansion; its four integration tests run with the external parser available.
- Retain DB_LOAD_OLD_JSON, exclusion-file and old-path migration support: existing installations may still need these paths.
- Retain the pinned ClickSend SDK and pytz dependency; no evidence supports replacing them in this phase. Remove only the obsolete commented unpinned ClickSend installation alternative.
- Inspected date parsing: the explicit strptime formats in picturesDB5.py include a year. No yearless parsing workaround is needed here.
- Python 3.13.5 tested; Python 3.14 and live third-party services remain unverified. No runtime compatibility paths removed.

## Phase 18i synthetic benchmarks

20,000 synthetic rows; 20 timed runs after warmup; median milliseconds. No production services or GUI.

```text
Raw SQLite connection + select 1: 0.023 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.114 ms median (20 runs)
Public anniversary query: 0.155 ms median (20 runs)
Public regular selection query: 0.141 ms median (20 runs)
Anniversary query plan: [(3, 0, 0, 'SCAN pictures'), (27, 0, 0, 'USE TEMP B-TREE FOR ORDER BY')]
Resize 4000x3000 to 1920x1440: 156.049 ms median (20 runs)
Background color 4000x3000: 98.663 ms median (20 runs)
JPEG load + brightness + RGBA: 85.197 ms median (20 runs)
```

Connection overhead is small in absolute terms. Full selection materializes rows; anniversary scan and sorting merit investigation. Image operations merit profiling on target hardware. No runtime changes or schema changes in this phase.

## Phase 19: background color optimization
Direct bicubic resize to 1x1 with reducing_gap=2.0 replaces copy + thumbnail.
208 tests passed; RGB/RGBA equivalence and source preservation tested on varied dimensions.
Same-session synthetic RGBA 4000x3000 median of 20 runs: 89.465 ms before,
70.159 ms after. No GUI or production workload measured.

## Phase 19d — index investigation

Run `python3 benchmark_indexes.py` for a 50,000-row synthetic comparison.
Candidate partial indexes cover visible pictures ordered by lastShownTS and timestamp,
with month/day leading for anniversary selection. The benchmark checks identical
ordered results across index configurations (synthetic timestamps are distinct).
No production schema changes yet: write overhead, storage and tied timestamps
need evaluation before deploying indexes. Existing benchmark/test script unchanged.
