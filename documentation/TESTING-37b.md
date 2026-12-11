# Phase 37b — Database integration testing

Added a real SQLite WAL snapshot regression test in `tests/test_database_utilities.py`. The test keeps a writer open with committed and uncommitted rows, invokes the production copy function, checks snapshot integrity and contents, verifies the writer transaction survives and rolls back, and checks temporary directory cleanup and absence of reported exceptions. Existing fixture mocks for external metadata and exception reporting remain. No production code changed.

## Verification

`python -m coverage run -m unittest discover -s tests`: 350 tests passed in 4.648 seconds.

`python -m coverage report`: 3066 statements, 830 branches, zero missing statements or partial branches (100%).

No live hardware, HTTP integration, or benchmarks were run. The test uses a local temporary filesystem and does not establish behavior on network filesystems or under arbitrary concurrent writes.
