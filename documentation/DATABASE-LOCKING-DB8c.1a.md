# DB8c.1a — Diagnose worker errors and contention

DB8c on raspad converged but reported repeated worker errors. The original
stress test aggregated errors without recording their operation or SQLite code.
This test-only increment reuses the exact DB8c stress test and instruments
registry reconciliation, outbound delivery, inbound consumption and receipt
publication. It records exception class or SQLite primary busy/locked category,
other SQLite numeric codes, attempted BEGIN counts, operation calls and maximum
operation durations. Returned delivery transport errors are counted separately;
the diagnostic does not record message payloads, names or filenames.

The original workload and a separate trial with an additional 8ms pause after
successful scanner photo processing are exercised on disposable catalogs. The
pause occurs outside the transaction. Both retain all original integrity and
acknowledgement assertions. Compare rates as well as counts: timing is sensitive
to scheduling and added diagnostic overhead. The diagnostic includes the registry
setup calls, so reconcile counts can exceed the number of worker cycles. A traced
BEGIN is an attempt, not necessarily an acquired write lock or committed write.
Errors raised outside the four instrumented stages are not categorized here.

The idle test establishes that even a drained outbox, unchanged registry and
already received immutable message still start transactions. The induced busy
test checks actual SQLite error classification and recovery after release.
No production policy or source code changes; DELETE journal mode retained.
Next: use target-host error breakdown and measurements to select a narrow
optimization; prioritize eliminating unnecessary transaction starts over hiding
errors or extending GUI waits. Full GUI and rclone performance are not measured.
