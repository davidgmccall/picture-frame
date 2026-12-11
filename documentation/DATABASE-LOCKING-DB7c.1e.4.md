# DB7c.1e.4 — Synchronization-safe restoration

The existing in-place SQLite backup restore could replace an entire catalog,
including local pending messages, receipts, logical versions and host identity.
The new `sync_restore` helper retains the live synchronization tables unchanged
and restores only ordinary catalog data, within one SQLite transaction. It
retains current rotation/mirror, visibility and text-keep metadata for all live
photo paths, then reapplies validated winning logical versions. The local clock
never moves backward. Incoming synchronization state is never adopted. A same-
identity snapshot may supply ordinary data; a foreign or unidentified snapshot
with synchronization state is refused. A legacy target cannot adopt any
snapshot containing synchronization state. Recovery of lost local history is a
separate lifecycle operation, not an ordinary restore.

A synchronized target requires identical ordinary table/index definitions,
no triggers/views/unknown ordinary tables, no unknown sync schema, and every
current photo path in the snapshot (exact spelling). Missing versioned photos,
invalid winning values, inconsistent clocks, invalid relationships, and
integrity failures abort the entire transaction. In particular, older snapshots
missing photos added since backup are refused instead of silently losing data.
Legacy snapshots into legacy catalogs still use the established online backup.

The application edit adapter and worker cycle take shared nonblocking local
restore locks. Restore takes the exclusive lock in addition to the existing
scanner lock and process mutex. A blocked transport cycle may cause restoration
to be deferred, but does not block local edits. No SQL write transaction spans
transport I/O. The lock file is persistent, not deleted. Low-level helper calls
outside these application routes must coordinate with restore themselves;
production activation remains closed. Existing legacy sync is unchanged.

Verification uses real disposable SQLite files, actual extracted restore hook,
previous isolated synchronization and database regression suites. No live
catalog, network, or Pushover contact. No migration or activation is performed.
The synchronized restore transaction may take longer on large catalogs; no
live performance measurement or full repository coverage claim is made.
