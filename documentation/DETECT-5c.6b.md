# DETECT-5c.6b — Conservative retention

The existing clevo recovery hook runs retention once per day and records completion of successful recovery workspaces. It does not change the cron schedule or sync.log. The installer runs a preview only.

For automatic cleanup and relocation backups, require matching intent and committed result, and for relocation require the matching latest reconciliation receipt. Preserve the ten newest hash-verified backups in each category, and prune only older backups at least 30 days old, at most five per category per day. Keep original intent and result JSON and a durable pruning record. Unfinished, invalid, conflicted, or unverified backups remain protected. No database content is changed.

For workspaces, record successful complete recovery results only. Retain the newest 20 marked log-only workspaces, those younger than seven days and any referenced by recovery state. Prune at most ten per day, only allowlisted logs and empty known subdirectories; unknown files, snapshots, backups and unmarked runs are retained. Existing baselines, releases, verification artifacts, bulk backups and recovery state are excluded. These exclusions deliberately prevent a universal hard storage cap.

All pruning takes the existing operation, scan and restore locks, defers on contention, checks private ownership and rejects links. A partial prune may leave a protected directory or a planned pruning marker; original transaction reports are not removed. Retention status: ~/.local/state/picture-frame/detection-runtime/cron/retention-v1/latest.json.
