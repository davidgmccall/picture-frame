# CI Phase 7d — Source-monitoring maintainability

## Scope

Refactor `SourceWatch._validate_changes()` without changing monitored roots,
settling, retries, callback scheduling, terminal restart behavior or warning
throttling. The three extracted helpers separate filesystem checks, content
validation and Node syntax checking. Existing exception handling stays at the
batch coordinator, including sanitized failure logging. Missing optional files
are skipped only after checking asset-root validity and rejecting symlinks.
Required entry points and package initializers must still exist. JavaScript is
still validated last, with an absolute Node executable, no shell, NODE_OPTIONS
removed, the existing two-second timeout and suppressed child output.

## Complexity (local AST estimate, pending Radon confirmation)

| Method | Complexity |
|---|---:|
| Original `_validate_changes` | 21 |
| Refactored `_validate_changes` | 8 |
| `_source_present` | 10 |
| `_validate_source_content` | 7 |
| `_validate_javascript` | 2 |

The original score is reproduced by the local AST calculation. The remaining
three grade-C methods/functions in this module are outside this increment.

## Regression

Two new tests exercise mixed text/JavaScript validation order, retry of the
entire pending batch, actual removal of NODE_OPTIONS from the child environment
without altering the parent, and permitted removals combined with a missing
required entry point. All 30 watcher tests pass against both the original and
refactored implementations, including real Node syntax checking and a real
headless exec replacement after worker/server cleanup.

Local Python 3.13.5: 491 tests discovered, 487 passed, four optional Pushover
skips. Application coverage 3625 statements and 1014 branches, zero missing;
source_watch.py 188 statements and 72 branches, zero missing. Ruff and Radon
are unavailable in the local environment; verify on clevo. No physical-device
restart or long-running performance test was performed. No production config
or live photo/database files are included or changed by the tests.
