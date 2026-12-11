# DB7c.1e.5c.3 — transactional baseline rehearsal

The plan is hash-bound and non-executable. Rehearse only against preserved local
catalog snapshots, not active databases. Each independent staged database retains
its original verified recovery copy. Within BEGIN IMMEDIATE, compare all metadata
with the inventory, initialize the six synchronization tables, apply reviewed
metadata, assign a common logical baseline version (counter 1), and queue missing
photo updates from a deterministic existing online owner. No missing photo rows
are invented. Clevo is registered but not contacted; it needs a separate fresh
baseline before activation. No message is published. No interlock marker is set.
Rollback includes metadata, versions, registry and outbox. A killed process
before commit is recovered by SQLite. Keep production in DELETE journal mode.
This rehearsal cannot prove current Dropbox state, current image bytes, or that
all legacy writers have stopped; coordinated fresh validation and production
cutover remain separate. The output is not a deployable catalog. An import-only
path without an online owner stops the rehearsal rather than guessing.
