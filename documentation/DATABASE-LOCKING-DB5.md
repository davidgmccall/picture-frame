# DB5 — multiprocess catalog contention regression tests

Test-only increment after DB1–DB4. No production Python, INI, cron, or journal mode changes.

Tests initialize temporary catalogs with the installed Connection class, then use independent Python processes with genuine SQLite transactions and POSIX advisory locks. The test suite checks process termination, reserved and exclusive locks, GUI fast-fail access, retry/rollback behavior, concurrent committed writes, import merge and consistent backup/copy snapshots. It asserts DELETE journal mode and integrity_check after contention. Child processes are cleaned up on failures; the installer bounds verification with a 180-second timeout. The test's read budget has a generous 4-second assertion for slow hardware; printed timings are observations, not performance guarantees.

The default verifier executes the selected installed database definitions in isolation, mocking logging and avoiding GUI, external services, and real configurations. `RUN_REPO_TESTS=1` additionally imports the full installed module through the existing test_support fixture and runs the new tests. The child workload is a controlled SQLite writer, not a complete scanner or real GUI. Import verification tests one merge contending with a local writer, not simultaneous remote inbox publication. Backup tests exercise an IMMEDIATE transaction; EXCLUSIVE backup stalls and WAL compatibility remain for DB6/DB7. No production database is opened. No Pushover messages are sent.

No runtime restart is required for this test-only increment. Existing source modifications are not overwritten. The install requires existing tests and documentation directories.
