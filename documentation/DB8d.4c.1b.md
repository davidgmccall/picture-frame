# DB8d.4c.1b
Disposable three-process workload, FULL synchronous mode, 10,000 synthetic rows.
Run with --directory pointing to a local directory on the catalog filesystem.
No existing database is opened. Reader uses no retry; two writers retry up to 40 times with 50 ms pauses and zero busy timeout. Operation latency includes retries; commit latency measures successful commit calls only. This is not an exact application workload or a storage-only benchmark. Exhausted operations are measured, not treated as integrity failures. Temporary files are removed on normal exit.
