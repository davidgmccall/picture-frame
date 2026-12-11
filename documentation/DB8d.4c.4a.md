# DB8d.4c.4a — Optional WAL configuration

Baseline: DB8d.4c.3b.1. The setting `DATABASE_JOURNAL_MODE` is optional,
case-insensitive, and accepts only `DELETE` (default) and `WAL`.

In both `picture-frame.ini` and `picturesDB5.ini`, use the same value for the
matching host section. For example, to select WAL for a future new local
catalog on raspad:

```ini
[raspad]
DATABASE_JOURNAL_MODE = WAL
```

Do not create a duplicate section if one already exists. No private INI is
modified by the increment. Leave existing hosts unchanged for this phase.
The setting controls creation only, not conversion: neither setting converts
an existing catalog, including an existing empty file. An existing WAL catalog
remains WAL even with the default setting. Do not remove a catalog to enable
WAL; deliberate migration of existing catalogs is outside this phase.

For a missing configured active catalog, WAL creation is restricted to known
local filesystems. A standalone WAL-mode SQLite file is initialized and closed
in a private temporary directory on the same filesystem, then published with
an atomic non-replacing hard link. An existing or concurrently created target
wins. Orphan sidecars prevent creation. Other catalog paths and transfer
snapshots retain their existing behavior. SQLite's default automatic checkpoint
policy is unchanged. All opens of a persistent catalog, including scanner,
slideshow and synchronization worker, use the file's persisted journal mode.
Use matching settings in both applications; a racing default-mode creator can
win without being converted. No synchronization code or logging was changed.

Verification uses disposable catalogs only. No live database, private INI,
remote transfer, service restart, Git commit, or migration is performed.
