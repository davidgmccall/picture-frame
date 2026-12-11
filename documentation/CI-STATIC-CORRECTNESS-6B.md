# Phase 6b — Python correctness

Baseline: the 199-file audited candidate (SHA-256 of archive
`12668d436bec357f58186b80d6727622e530aff03df62bf13ac0bfd89d33d596`)
plus Phase 6a's test increment. No dependency version or lockfile changes.

## Findings addressed

- B023 (10 reported locations): explicitly bind each loop iteration's values
  in the animation-memory benchmark median helper and database-query,
  database-utility, display-navigation and image-processing test callbacks.
  All callbacks currently run synchronously; this removes a latent late-binding
  hazard without changing the application's asynchronous behavior.
- B905 (9): use `zip(..., strict=True)` for equal-length sequences in CI lock
  generation/auditing/checking, benchmark samples, navigation tests, menu
  tests and the two messaging fixtures. A mismatch is now an error rather
  than silent truncation. All supported Python versions have strict zip.
- B904 (1): explicitly chain the missing-file exception when the photo root
  disappears during a scan. The existing OSError type and message remain;
  the original FileNotFoundError is now the explicit cause. The existing
  scanner regression verifies that cause and preservation of database rows.
- Rollback test isolation: import sqlite3 at module scope in
  test_database_queries, before load_database temporarily patches sys.modules.
  Previously the first import could occur inside the patch, which removes
  newly imported modules upon exit, and a later import could expose different
  exception classes. The isolated rollback test failed on the baseline
  despite the correctly raised IntegrityError; pre-importing sqlite3 makes
  it pass. Remove the three redundant method-local imports. Production
  transaction logic is unchanged.

No lint exclusions or automatic fixes were added. Remaining Ruff stylistic
findings, Vulture findings and ShellCheck findings are deferred to 6c/6d.

## Verification

Local Python 3.13.5, coverage 7.13.3, Source Monitor v1.0.0 source available
on PYTHONPATH: standalone rollback test passes; all 21 database-query tests
pass; 483 application tests discovered, 479 pass, four optional Pushover
skips, 3,578 statements and 1,008 branches at 100% coverage. All 14 CI utility
tests pass; dependency lock and supply-chain check pass. Small headless
animation memory benchmark (all three cases, 64x64 source, 80x80 canvas,
8 steps, 2 iterations, 8 warmup, 1 trial) passes ownership, tick, FD/thread
checks. Stability benchmark (4 measured iterations) has zero FD/thread
growth. These are smoke tests, not performance comparisons.

The first animation benchmark invocation used parameters below its minimum
and was rejected by argument validation; the corrected invocation passed.
Ruff was unavailable locally; all 20 findings were addressed at source
level, but scanner confirmation remains pending in Phase 6e. No live Pi,
JavaScript, hosted CI or locked-wheel regression was repeated for this
increment. Re-run the isolated regression and credential audit after the
corrective phases.
