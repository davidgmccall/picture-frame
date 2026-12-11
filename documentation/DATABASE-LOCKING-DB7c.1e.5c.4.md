# DB7c.1e.5c.4 — fresh production cutover preflight

Controlled production migration is split at the final preflight boundary. Do not
activate the fence or enable new synchronization until the next explicitly
approved cutover increment. This installer adds a read-only validation module,
tests and documentation. Existing application source and private INIs are not
changed. Verification uses temporary databases and disposable fence state.

On raspad, --preflight validates the exact reviewed plan and preserved evidence,
checks matching installed source on all three online hosts, requires local
catalogs in DELETE mode and consistent disabled synchronization configuration,
collects fresh private backups via SQLite online backup, compares metadata and
pending import hashes/rows, rehashes the 695 previously inspected photo paths,
and repeats catalog and import checks after the image audit. Differences are
reported as counts; no changes are automatically accepted. No SQLite connection
opens a remote transfer database. No connection to clevo is made. Ordinary
slideshow timestamps are excluded from the comparison. Private copies remain
on each host; the coordinator holds only reports and digests. Retain all copies.

The process inventory is advisory, not a lock or proof that all writers stopped.
The checks run while displays are running; rclone cache freshness is not proven,
and sources/files can change after validation. Final cutover must quiesce the
applications, scheduled scanners and any legacy publishers, refresh transfer
visibility, acquire the interlock and repeat checks inside the actual migration
transaction. Do not deploy the rehearsal or these fresh copies over live catalogs.
No live catalog writes, persistent fence, message publication, or activation are
performed by this increment. If stale, refresh the affected inventory/evidence
and regenerate a reviewed plan rather than bypassing the gate.
