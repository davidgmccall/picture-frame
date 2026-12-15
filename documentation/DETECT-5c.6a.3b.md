# DETECT-5c.6a.3b — Reviewed legacy cleanup

This increment removes only the ten obsolete EmilyAndy duplicate rows from the
clevo catalog, provided the prior 6a.3a audit and a fresh Dropbox inventory agree
and the exact ID/path/show values remain unchanged. No photo or Dropbox writes.
The default CLI is a preview; `--apply` explicitly enables the reviewed write.
The installer runs the reviewed cleanup as authorized for these ten rows.

The cleanup holds the detection operation, scanner and restore locks, takes a
SQLite immediate transaction, rejects unknown tables/triggers and every sync_*
object, and makes a consistent SQLite backup through a separate read connection.
It verifies every table and schema against the backup, checks integrity and
foreign keys, and compares every surviving row before committing. A failure before
commit rolls back all changes. The intent, SHA-256 backup and result are retained
in the private verification run. Other missing rows are reported but not removed.
Repeated runs accept already absent IDs only if neither the path nor ID was reused.
No row is removed if it has returned, has a possible same-basename relocation,
or cannot be checked due to missing mappings or remote listing failures.
Path-specific text_keeps decisions are intentionally preserved.

This does not infer CameraUploads moves from names. No pre-move content hash or
other proven identity is available for a missing original; destination rows may
already exist and contain their own metadata. Possible moves are retained for a
later evidence-backed reconciliation. The ordinary legacy scanner (including its
existing removal behavior), cron, sync.log, and synchronized catalog handling are
unchanged. This is a bounded reviewed cleanup, not an unattended deletion policy.
