# DB7c.1e.5c.1 — guarded migration plan

This is the first portion of DB7c.1e.5c. No production changes, legacy writer
switches, sync activation, remote connections, or catalog writes are made.
The plan is deliberately non-executable. It binds the exact reviewed
inventories and image evidence to SHA256 digests reported by the user.
Checksums detect unexpected changes; they are not cryptographic signatures.

For each rotation conflict, require all three host votes, identical photo
bytes and valid identical EXIF, matching effective transforms for every
observed value (including any pending import), and a non-EXIF-dependent
raspad value. Preserve that observed value, not an invented rotation or a
majority choice. This proves equivalence, not visual correctness or manual
edit provenance. Refuse nonrotation conflicts or contradictory evidence.

The plan stores complete uncontested metadata and selected decisions, per-host
expected and desired changes, and deferred paths. Never insert missing photo
rows. Keep text is additive. Preserve the pending clevo import and replacement
eligibility. No online clevo connection is required. Private output contains
photo paths; share only summary.json, not plan.json or inventory files.

A separate read-only stale-catalog guard uses a bounded local SQLite backup
and compares all relevant metadata with the exact inventory. It ignores
slideshow timestamps and rejects already migrated catalogs. It is not called
by the installer and not an interprocess lock. Before any application of the
plan, quiesce legacy writers and scanner, verify fresh metadata, photo bytes
and import manifest, repeat checks inside the actual write transaction, and
preserve local backups. Legacy cutover interlocks, write transaction, recovery
and production activation remain subsequent increments. Keep SYNC_ENABLED=False.
