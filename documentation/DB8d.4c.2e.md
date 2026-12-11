# DB8d.4c.2e — Mixed journal-mode interoperability

Three four-host scenarios exercise durable fan-out, real file publication, consumption, duplicate suppression and acknowledgement over three cycles: all DELETE, raspad WAL, and inverse mixed mode. Conflicting offline visibility edits and independent rotation/text edits converge to identical field versions. Each host retains its journal mode and passes integrity checks; receipt counts match incoming messages and no SQLite sidecars or partial files appear in transport.

No production code or logging changes. Tests use disposable local catalogs and a local transport directory, not live Dropbox or simultaneous worker threads. Snapshot backup/restore are covered by preceding increments; this phase exercises the message protocol.
