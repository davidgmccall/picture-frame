# DB8d.4c.3b — Process crash recovery

Disposable catalogs are tested using SIGKILL after a committed transaction and during a subsequent uncommitted transaction. Both DELETE and WAL are covered. WAL autocheckpoint is disabled in the child to retain committed frames. The actual export implementation is exercised after recovery. Separate tests verify preservation of synchronization history and release of scanner and restoration locks after abrupt death. Existing checkpoint, backup and restoration tests are rerun.

No application code, production journal mode or synchronization logging changes. This is process-death testing, not physical power-loss testing. Termination inside a checkpoint and direct synchronization-worker lock death are not specifically exercised by the new tests.
