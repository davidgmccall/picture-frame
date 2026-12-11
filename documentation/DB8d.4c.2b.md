# DB8d.4c.2b — Startup verification compatibility

Accept DELETE and WAL in the read-only running catalog health check and report the actual mode. Preserve all other checks, migration and cutover requirements, and logging. No journal mode activation is performed. Tests cover DELETE and a WAL catalog with a committed uncheckpointed logical clock update.
