# DETECT-5c.6a.3d.2 — Organizer relocation receipts

The native Dropbox organizer on clevo moves top-level Camera Uploads files to
`Camera Uploads/YYYY/YYYY-MM/<filename>`, not to `Pictures/all`. Both catalog
aliases (`CameraUploads` and `Camera Uploads`) are recognized for old and new
paths. Earlier cross-tree receipts remain supported. Test fixtures explicitly
close SQLite connections to avoid the ResourceWarning reported in 3d.1.

The organizer continues to use its existing wrapper and timestamp convention.
It records private pre-move receipts for already-indexed files and checks the
moved bytes against the receipt. Unindexed uploads continue without a receipt;
there is a possible race with the scanner indexing such a file between the
catalog lookup and the move. No catalog writes are authorized. Existing target
files, ambiguous catalog paths, unsafe mappings and missing/inaccessible
catalogs cause deferral, rather than a blind move or overwrite. A move that
completes but fails post-move verification leaves the receipt for investigation.

Receipts reside under `${XDG_STATE_HOME:-$HOME/.local/state}/picture-frame/relocation-receipts`.
An organizer lock prevents concurrent instances of the new organizer, but does
not coordinate with unrelated external file operations. Reconciliation and
retention are separate increments. The new script is clevo-only; it is not
intended to run against Pi catalogs. No new cron entry or sync.log changes.

The installer checks exact original source versions and preserves backups and
file modes. It does not execute the live organizer or touch the catalog or
photos. The supplied wrapper source was not available; integration tests
exercise the shell body through a disposable sourcing wrapper.
