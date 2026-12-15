# DETECT-5c.6a.3e — Bounded automatic legacy cleanup (clevo)

Existing full recovery and baseline replay now invoke an audit plus a conservative
absence policy, under the same operation, scanner and restore locks. No new cron,
photo writes, remote writes, or sync.log changes. Installer smoke is observe-only.
The audit report remains advisory (`deletion_authorized: false`).

Only Pictures-namespace rows missing locally and remotely without a same-basename
candidate can accrue evidence. Camera Uploads, synchronized catalogs and ambiguous
moves are excluded. Require seven elapsed days, at least three independent samples
at least 24 hours apart, successful observations no more than 48 hours apart, stable
catalog/root/anchor identity and unchanged complete row, people and text-keep
fingerprints. All accessible catalog paths must match remote path and size; both
remote roots must be nonempty. Unsafe classifications, >20 exceptions or >0.1% of
the catalog defer cleanup. Remote listing count reductions >5% reset evidence.
The normal all-present cycle needs no remote request. Failed observations reset the
chain. At most ten rows per run. A fresh full listing and transaction-time checks
are mandatory before each deletion; retain a verified full database backup,
intent and result. Do not delete photo files or text-keep overrides.

This is sustained-absence evidence, not proof of deletion as opposed to an
unrecorded rename with a different filename. Historical moves and Camera Uploads
must be reviewed separately. No Pi activation; no automatic merging of conflicts.

State: ~/.local/state/picture-frame/detection-runtime/cron/automatic-cleanup-v1/
`observations.json`, `cleanup-*/before-cleanup.db`, `intent.json`, `result.json`.
Existing advisory latest.json remains in cron/missing-audit-v1. Existing recovery
log and failure notification mechanism record results. Backup retention is a
separate increment. To disable, restore the verified prior retry-cron.bash under
both the notification guard and recovery locks; do not remove backup evidence.
