# DETECT-4a — Resumable bulk analysis foundation

This increment adds a controlled bulk producer. No existing runtime entry point,
configuration, manual synchronization, catalog schema or journal mode changes.
The driver/activation is deliberately deferred to DETECT-4b/5.

- Caller supplies an idle read-only local catalog connection and a separate
  idle SQLite checkpoint connection in a private per-host/per-catalog state
  directory. Never place the checkpoint SQLite database on rclone or Samba.
  Driver must serialize checkpoint users with the existing scanner process lock.
- `run_batch` prioritizes recently displayed visible photographs and attempts
  at most the requested number, skipping current completed results. Missing
  dimension stamps do not prevent analysis. Completed negative results count
  as completed. Failures returning None are retried after unattempted photos;
  detector exceptions stop the run and retain completed checkpoints. A future
  driver must distinguish per-photo decode errors from engine failures.
- Each successful classification is verified against fresh photo fingerprints,
  recipe, catalog orientation, and visibility. The current implementation
  conservatively rehashes around classifiers that themselves hash; measure
  real I/O before optimizing. No expensive hashing occurs under a write lock.
- Results are saved per photo and kind. A changed local stamp, recipe or
  orientation invalidates the checkpoint. Local stamps are not exported.
- `publish_ready` exports current completed records in stable path order, at
  most 16 per batch to stay within the existing wire-size ceiling. Retrying
  identical batches is idempotent. Earlier immutable files are not removed;
  receivers must validate bytes and orientation as in DETECT-2/3.
- No live catalog writes, model installation, cron changes or network delivery
  are performed by the installer. A future driver must bind state to catalog
  identity, validate local paths, manage model and OCR recipes, handle stamp
  refresh/import conflicts, and apply results under existing scanner locking.

The tests use separate on-disk SQLite files, verify production catalog bytes
unchanged, interruption recovery, retry ordering, invalidation and transfer
publication. The full regression and coverage gate runs on clevo.
