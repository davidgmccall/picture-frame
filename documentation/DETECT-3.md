# DETECT-3: Portable face result exchange

Extends DETECT-2 with version 2 face-only batches; version 1 text batches
retain their original format. The receiver validates the version in the
filename and payload, the checksum, expected sender, and record fields.
Manual metadata synchronization is unchanged. No scheduled activation.

`face_detection_transfer.face_recipe(model_sha256)` identifies the current
640px YuNet algorithm, model digest and detector parameters. The producer
must use the verified model with the existing default detector parameters.
`classify_face_entry(root, row, model_sha256, detector)` calls the existing
EXIF/manual orientation pipeline and verifies stable file content before and
after detection. It validates individual normalized boxes and transfers their
union; successful no-face scans have value null. Decode or inference failures
propagate and must not be published as negative results.

Use `detection_transfer.publish_batch(directory, sender, entries, version=2)`
and `read_batch(path, sender)` for face transfers. The receiver uses
`apply_face_entry(connection, root, entry, model_sha256)` with the expected
producer model digest. No OpenCV runtime or model file is required by the
receiver. Content hashes, orientation, recipe and local dimension stamps must
match; the local scan key is constructed with SQLite json_array to match the
existing scanner. Current conflicting local detections are retained; stale
local keys can be replaced. A completed negative result stores a non-null
scan key and SQL NULL face bounds. No text, visibility, rotation or Keep
fields are changed. A failed transaction rolls back. Only a caller-validated
local catalog under the existing scanner lock may be used. No remote SQLite.

Tests use actual image files, the existing orientation and display cache
functions, deterministic detector doubles and disposable local catalogs.
No live YuNet inference is claimed for these tests. Legacy face cache entries
cannot reliably distinguish unreadable images from negative detections; do
not export them without fresh analysis. Existing local conflicts are retained
pending explicit producer ownership rules. Model identity must be pinned by
configuration; never infer it from an untrusted incoming record. The portable
recipe does not yet include the OpenCV/Pillow version; use a single verified
producer for now. Before activation: scanner locking/local mount validation,
alias handling, text invalidation and provenance, durable bulk progress,
receiver scheduling and all-host delivery tests. Keep shared transfer files
private. No private INI, production database or journal mode changes.
