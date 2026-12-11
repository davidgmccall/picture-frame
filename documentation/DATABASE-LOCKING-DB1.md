# DB1 — Prevent overlapping scanner processes

The scheduled `picturesDB5.py` scan acquires a nonblocking POSIX `flock` before logging or opening a catalog. The persistent sidecar is `<resolved FRAME_DB>.scan.lock`; all updated scanner entry points resolving to the same catalog pathname share it. A second scanner prints a skip message to stderr and returns 0, leaving the enclosing synchronization job's success status unchanged. Other lock I/O errors propagate rather than scanning without protection. Closing the descriptor releases the lock, including on exceptions and process termination. Do not remove a lock file while a scanner could hold it.

The slideshow and `--review-text` do not take this lock. The lock is advisory, local to the catalog filesystem, and cannot prevent interference from older scanners, unrelated SQLite writers, or hard-link aliases. No changes are made to SQLite journal mode, the catalog itself, cron, or INIs. Scanner-versus-slideshow SQLite contention remains for DB2 and later phases.

The increment also corrects collage MMS export to read the EPS file from `MMS_DIR` instead of `WEB_DIR`, and updates the repository regression expectation.
