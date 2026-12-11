# DB8d.4c.1b.1
Allow up to 10 seconds of SQLite busy waiting during worker initialization only. Restore zero busy timeout before signaling readiness. Poll worker exit codes while collecting readiness and results; terminate and join remaining workers on failure. No production source or workload policy changes.
