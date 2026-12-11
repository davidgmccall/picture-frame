# Phase 7f.5 — Database operation policy consolidation

## Scope

Consolidate the duplicate lock, connection lifetime and exception-reporting
policy shared by `_fetch` and `_update_picture` in `picturesDB5.py` into
`_run_locked`. The same database lock encloses the same connection lifetime,
query operations and logging. SQL strings, parameter order, public signatures,
return values and the exception propagation policy are unchanged. Update and
refetch remain inside the same lock and connection context.

The existing AST-based frame database fixture now includes the helper. A new
regression test checks the order of lock acquisition, connection entry,
operation failure/cleanup, logging and lock release, and exception identity
for both read methods and the update method. It exercises failures at context
entry, operation and context exit.

No source-monitor, Pushover, dependency, web, deployment or application
configuration changes. No personal files or previous phase documentation are
modified. This is a small duplication reduction rather than a claim of reduced
total lines or removal of the database lock. The additional helper changes
traceback stack depth but not the propagated exception or SQL behavior.

## Verification

Local CPython 3.13.5 checks: 78 database tests, 3 frame-database tests, 39
source-watch tests and 20 deployment tests passed; independent deployment
statement and branch coverage was 100%. The database remaining suite was
rerun after rearranging the new test helper. SourceMonitor 1.0.0 was retrieved
from GitHub and its two Python file blob hashes matched. The complete local
coverage run timed out; full regression/coverage, static analysis and Node
checks are required on the target before accepting the increment. Pushover
1.1.0 source was located on GitHub but not installed or tested here.
