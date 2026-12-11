# DB8d.4c.2c — WAL backup and export regression tests

Six new tests exercise Connection.backup and copy with real disposable SQLite catalogs. WAL auto-checkpointing is disabled; a separate writer holds an uncommitted transaction after committing a row to WAL. The published snapshot must contain the committed row only, have DELETE header bytes and journal mode, pass integrity_check, and leave no sidecars or staging files in the transfer directory. The active source retains its mode and pending transaction. DELETE-mode controls are included.

The rclone branch is exercised by mocking mount classification only; publication and staging use real local filesystem operations. No actual Dropbox mount, crash recovery, or sustained concurrent write workload is tested here. The legacy fence is isolated in a temporary directory. No application code, production configuration, or synchronization logging changes.

Verification: six new tests plus existing database utility and processing suites.
