# DETECT-2: Bounded text classification exchange

This increment implements a controlled text-result producer, immutable file
transport and guarded local catalog importer on top of DETECT-1. It does
not enable scheduled publication or import yet. The public application
entry points and current manual synchronization protocol are unchanged.

## Contracts

- `text_recipe(language, engine)` derives a portable recipe ID from the
  explicitly supplied OCR engine identity (include engine version, language
  model content digest and any other environment differences affecting the
  result) and the text-review-v1 classification algorithm. Consumers must
  be configured to trust the same recipe; they need not install Tesseract.
- `classify_entry(root, row, recipe, classifier)` fingerprints the stable
  original bytes before and after fresh classification. The caller supplies
  the existing OCR decision from `text_review.inspect_photo`. Unreadable
  results are not negative classifications. Existing local flags of unknown
  provenance must not be exported as freshly computed results.
- `publish_batch(directory, sender, entries)` publishes a canonical,
  SHA-256-named immutable JSON file with at most 128 entries and 512 KiB.
  Identical publication is idempotent; .part files are never consumed.
  Relative path hints are included to avoid hashing an entire collection
  for every received batch. No image bytes, OCR words, local stamps or
  credentials are transferred. Keep these files in private shared storage,
  not a public Git repository. The hash validates integrity, not sender
  authentication; the caller must control the exchange directory and
  expected sender. No deletion, remote SQLite or WAL changes.
- `read_batch(path, sender)` validates checksum, sender, bounded canonical
  schema and unique path hints. Only text records are accepted in DETECT-2.
- `apply_entry(connection, root, entry, recipe)` requires a caller-validated
  idle LOCAL SQLite catalog. The caller must enforce the existing local
  catalog/mount policy and scanner lock before using the importer. It
  matches an exact local relative path (aliases are deferred to later
  integration), verifies actual bytes, orientation, recipe and local
  dimension stamp, then uses a short write transaction to recheck the row
  and file stamp. It updates only text_only and text_scan_stamp. Missing,
  unavailable, stale, changed and conflicting records are not applied.
  Duplicate imports are no-ops. The pre-existing manual Keep decision
  always remains intact. SQLite write errors roll back rather than count
  as successful delivery.

## Tests and activation boundary

The new tests exercise publication, corruption, duplicate delivery,
transaction rollback, mutation, and copies with differing local timestamps
against disposable local SQLite databases. No production catalog is opened.
The installer verifies the exact DETECT-1 and DEBUG-1b prerequisites and
uses the existing strict full-application coverage gate.

Before scheduled activation, integrate recipe/engine discovery, bounded
resumable work, alias resolution, shared-directory routing and local catalog
lock validation. Fix/revalidate legacy text flag orientation invalidation
on subsequent rotation edits; the current text cache uses only the file
stamp. Track imported recipe provenance and invalidate old flags on recipe
changes. Avoid conflicting locally scanned classifications by defining
producer ownership; do not override manual decisions. Add face transfer in
DETECT-3, bulk backfill and resume in DETECT-4, and actual all-host delivery
verification in DETECT-5. All shared settings belong in [DEFAULT]; only
explicit producer/load differences belong in hostname sections. No private
INI is included or changed by this increment.
