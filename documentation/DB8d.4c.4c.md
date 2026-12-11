# DB8d.4c.4c — Production WAL pilot preparation

Baseline: DB8d.4c.4b. Installation adds maintenance tooling, tests and this
document only. Normal startup, production journal mode and synchronization
logging do not change. No conversion is part of installation or verification.

## Gates

1. Install and verify on clevo. Extract the same archive outside the repo
   on raspad and run `bash wal-pilot.bash preflight ~/bin/all/picture-frame`.
   This reads runtime source hashes, both private INIs, filesystem metadata
   and the SQLite header without opening the catalog through SQLite. Source
   mismatches must be resolved first. The preflight may run with the display
   active. It does not establish readiness for conversion by itself.
2. Check the actual FRAME_DB from both running applications' logs. The
   catalog must be on local ext4, not managed by cloud or raw file sync.
   Check that both launchers and every other database writer use SQLite
   with the WAL-reset fix (https://sqlite.org/wal.html#the_wal_reset_bug).
   The reported 3.46.1 is not a fixed upstream version. The tool refuses
   enable on versions below 3.51.3 except the fixed 3.44.6 and 3.50.7
   release branches. A vendor backport requires independent review; there
   is no bypass. Do not upgrade packages blindly or enable WAL yet.
3. After readiness is independently confirmed, stop slideshow, scanner,
   sync writers, scheduled jobs, automatic restarts and all other catalog
   access. Ensure backup space and that neither the catalog nor backup
   directory is copied by cloud sync. Explicit enable and rollback require
   the confirmed catalog path and `--maintenance-confirmed`. Use the same
   fixed Python runtime as production. See `wal-pilot.py --help` for the
   interface. Keep all other hosts in DELETE. The standalone script checks
   source again, requires raspad and the normal application user, obtains
   cooperating process locks and an exclusive SQLite lock, validates
   integrity and logical content, then creates a private checksummed backup
   of the catalog and both INIs before modifying mode and host overrides.
   Backup files include private configuration: never upload or synchronize
   them. On any failure do not restart; inspect the actual mode and both
   INIs. The operation is not atomic across three files; retries require
   inspection. Rollback checkpoints and converts the current live catalog
   back to DELETE with a fresh backup, preserving edits since enable.
4. Once enabled and verified, restart with the usual launchers; check scanner,
   slideshow and synchronization logs and error rates. Do not delete SQLite
   sidecars manually. Actual live operation remains untested in this phase.

The known SQLite bug is a separate blocker from filesystem capability. Tests
use disposable catalogs, not production data. A passing disposable test is
not proof that an affected SQLite runtime is safe under concurrent writes.
