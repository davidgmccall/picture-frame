# DETECT-1: Portable detection identity

Goal: clevo performs most OCR and YuNet work, with reusable analysis results
available to all frames. Settings common to hosts belong in `[DEFAULT]`,
with explicit per-host overrides. No private INI is included in this increment.

## First increment

`pictureframe/detection_cache.py` establishes a strictly validated, bounded,
canonical version-1 result format. The SHA-256 is of the full original photo
bytes, not the filename or host-specific timestamps. The record contains its
manual orientation (including the distinct unset mirror value), a detector
recipe digest and either a boolean text-only flag or normalized face-group
bounds (null is a successful negative face result). It contains no names,
photo paths, OCR transcript, local file stamps or image bytes. The recipe must
include the detector/algorithm revision, model digest where applicable,
language/thresholds and other result-affecting parameters before deployment.
The receiver must validate the actual local bytes and current orientation and
recipe, then use its *own* file stamp when binding to the existing cache.
A file changed during hashing is rejected. The importer must revalidate the
local stamp and row identity under its update guard before committing.

This is a foundation, not an enabled transport or catalog migration. The
existing scanners, debug overlays, synchronization of manual edits and
local cache schema remain unchanged. No database writes or settings changes
are introduced. Do not claim a pre-existing local scan as portable until
its photo bytes and recipe have been verified (rescan if provenance is
unknown). A content hash is not proof of a trusted detector or sender;
future transport must also validate its source and checksum, and use a
bounded, idempotent, atomic publication/import protocol. Use local SQLite
only; never open a live shared rclone database. Reject stale, invalid or
conflicting results without overwriting manual visibility, rotation, mirror
or Keep decisions. No automatic WAL conversion.

## Remaining steps

- DETECT-2: bounded text-result producer/importer and recipe validation.
- DETECT-3: face-result producer/importer including no-face results.
- DETECT-4: resumable bulk work on clevo, refresh missing local stamps,
  prioritize recently displayed photos, and measure inference/hash costs.
- DETECT-5: enable shared results on all hosts, test local/remote and
  offline/retry paths, preserve host-specific fallbacks. Avoid redundant
  detection on the Pis when a valid shared result exists. Keep bounded
  resource use and explicit overrides. No live activation before testing.
