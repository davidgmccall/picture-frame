# DB6 — WAL compatibility audit

Decision: retain DELETE on every production database. This is a test and documentation increment, not a migration.

## Source findings

- `Connection.backup` and `copy` use SQLite online backup, so committed WAL content should be captured even before checkpoint. Verify the published main file independently. Explicitly require DELETE mode for future transfer snapshots instead of depending on backup implementation defaults.
- `copy` publishes with `os.replace`; `Display.importDB` uses this to replace the local catalog. Replacing a database with existing connections can split access between different file identities and is unsafe with WAL sidecars. A thread RLock and scanner-only flock do not coordinate all connections. Require exclusive maintenance coordination across all catalog users, or an in-place transactional restore, before any live replacement.
- `merge_db` reads through SQLite, but commits pictures and text-keeps separately, publishes a backup and then deletes the inbox. This is not one atomic end-to-end transfer. Do not delete a WAL inbox main file while live connections or sidecars are present.
- `update_import_dbs` uses shutil.copyfile of an existing import DB and shutil.move from temporary storage. Raw copies omit committed WAL frames; cross-filesystem moves can expose partially copied files. Keep inboxes self-contained DELETE snapshots; use same-directory staged publication and coordinate concurrent writers before any WAL rollout. Dropbox synchronization is not an inter-host lock.
- `Display.exportDB` invokes copy; periodic backup/import calls can still run in background. Do not synchronize active catalogs, WAL or SHM files; exclude these and temporary staging files from any applicable transfer. The uploaded sync_framepi5.bash syncs photo subdirectories (all and CameraUploads), not the catalog at FramePhotos root; other sync scripts/configurations remain unverified.
- DB1 scanner lock is not a catalog-wide maintenance lock. Startup and shutdown require auditing all catalog users, including external scripts. Do not remove journal sidecars manually.

## SQLite runtime gate

SQLite 3.46.1 was observed on raspad. The upstream WAL-reset corruption bug affects versions through 3.51.2; fixed in 3.51.3 and later, with backports 3.44.6 and 3.50.7. A vendor backport may exist; version alone cannot establish it. Check Python's linked SQLite, not just the sqlite3 CLI. See https://sqlite.org/wal.html#the_wal_reset_bug and https://sqlite.org/changes.html.

## Test scope

Disposable single-host WAL catalogs, controlled writer with no concurrent checkpoint/write stress; test SQLite online backup/copy, raw-copy negative control, merge and offline mode round trip. No live catalogs opened. The negative control passing demonstrates why raw copying is unsafe. A PASS does not authorize WAL migration or demonstrate absence of the upstream corruption race.

## DB7 prerequisites

Confirm patched SQLite on each host and local filesystem; ensure all transfer targets are standalone DELETE snapshots; fix active replacement and transfer coordination; audit external consumers and sync configuration. Benchmark disposable catalogs only, after reviewing runtime risk. Preserve DELETE as the default. For a future offline rollback, stop all catalog users with watchdog coordination, save a verified SQLite backup, checkpoint and check the result, switch to DELETE, verify integrity and restart. Never delete WAL/SHM by hand. Do not execute migration or rollback against production in DB6.
