# DB8d.4b.3
Handle exhausted SQLite busy/locked errors in scheduled scan stages with exit status 1 and stage elapsed time (not exact retry time). Unexpected operational errors still propagate. Existing connection and process-lock cleanup remains in place. No schema or journal changes. Sync wrapper notifications remain a separate phase.
