# DB8d.4b.2 — Scanner photograph transaction recovery

The scheduled scanner context introduced in DB8d.4b.1 now permits 40 atomic photograph write attempts instead of eight. Other callers retain eight attempts. The existing 250 ms timeout cap, rollback checks, 50 ms retry delay and 8 ms post-commit pacing remain unchanged. Legacy path operations are not replayed as part of the photo transaction. Persistent contention still raises an error. Tests exercise recovery beyond eight attempts and exhaustion at 40 using independent SQLite connections. Full regression and deployment remain pending.
