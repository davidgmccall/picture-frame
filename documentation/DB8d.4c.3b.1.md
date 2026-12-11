# DB8d.4c.3b.1 — Additional process crash recovery

A FULL checkpoint blocked by an older reader is killed after a PASSIVE probe observes checkpoint-lock contention. Committed rows, reader consistency, integrity and subsequent TRUNCATE checkpoint are verified. This tests interruption while waiting, not specifically during page writes or fsync. A real SyncWorker._run lock owner is killed during a substituted cycle; a second worker acquires the same persistent zero-byte lock file. No live transport, production catalog or logging changes. Physical power loss is not simulated.
