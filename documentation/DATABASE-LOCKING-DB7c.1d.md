# DB7c.1d — Logical conflict resolution (inactive)

The dormant protocol now supports V2 update envelopes with a persistent positive
Lamport counter and a UUID4 event ID. The message UUID remains distinct per
recipient; a local edit fan-out shares its logical version. V1 bytes and
acknowledgements remain compatible. V2 filenames use `pf-update-v2-`; the
acknowledgement envelope is unchanged and binds the exact message SHA256.

For each resolved photo path, rotation and mirror form one atomic field group,
visibility is separate, and text keep is additive (no removal in this protocol).
Choose the maximum tuple `(logical_clock, sender, event_id)` per group, not
`created_ns`. A local edit advances the persisted maximum observed counter by
one. Truly concurrent edits have no objectively knowable real-time order; the
sender and event UUID provide deterministic tie breaks, not proof of recency.
A stale valid update receives a committed receipt and can be acknowledged without
changing the winning field. Older V1 messages cannot supersede an existing V2
field; where no V2 version exists, V1 still has arrival-order semantics.

`sync_ordering.queue_edit()` owns a bounded-busy-timeout local SQLite transaction
and commits local metadata, versions, logical clock and recipient-specific outbox
rows together. It accepts an explicit configured recipient-to-catalog mapping,
not a discovery list. Offline recipients remain included; no network I/O occurs
inside the edit. The caller schedules delivery separately. The consumer records
version changes, logical clock and receipt in the same transaction. Neither
remote messages nor acknowledgements are deleted. Existing application runtime
entry points are not modified or activated.

## Activation gates

- All active senders must use the versioned edit API; direct metadata edits and
  legacy imports would bypass version tracking. V1-only clients cannot read V2.
- Explicitly configure recipients, including offline hosts. Migration must drain
  or reconcile old shared import databases and prevent concurrent legacy writes.
- Prevent restoring a catalog with older clock, field versions, outbox or receipts;
  replacement/reinstallation needs a replay/reconciliation procedure. The event
  UUID tie-break alone does not make clock rollback safe.
- The logical counter only orders causally observed edits, not absolute time. A
  concurrent edit from a long-offline host may lose a tie or have a lower counter.
- Resolved photo paths must remain stable; renames and catalog recreation require
  reconciliation. Alias precedence matches DB7c.1b (exact path first).
- Equal-version contradictory payloads are rejected if that version is current;
  this is not an authenticated Byzantine conflict protocol. Shared transfer access
  must be trusted. Acknowledgement integrity is not authentication.
- No SQLite database should be opened directly on an rclone mount. No production
  journal mode changes. All tests use disposable local catalogs and a simulated
  transfer directory. Full repository regression and coverage remain outstanding.
