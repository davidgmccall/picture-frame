# Phase 32a — Unused fields audit

Removed the unused `StreamToLogger.linebuf` initialization. Writes are already
forwarded directly to the logger; no buffering behavior was changed. Added a
regression test for consecutive writes, custom log level and whitespace-only writes.

Retained Display fields referenced by GUI menus, transitions and lifecycle helpers
(including dynamically accessed webCheckThread). Retained package re-exports,
module-level webserver streams and benchmark image references (which preserve
object lifetime during memory measurements). No webserver changes.

Baseline: 324 tests, 2946 statements, 790 branches, 100% coverage.
After cleanup: 325 tests passed, 2945 statements, 790 branches, 100% coverage.
