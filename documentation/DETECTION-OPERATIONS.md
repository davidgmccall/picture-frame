# Photo detection, deployment and recovery

## Scope

Automatic caches for raw dimensions, text-only classification and face bounds are local to each catalog. Manual visibility, rotation and mirror overrides, people associations, and text Keep decisions are separate metadata. A stale or failed automatic scan is not a reason to delete a photo. A missing file is not necessarily a deletion: verify storage, remote availability and possible moves first.

## Display and scanner configuration

Copy the tracked example INIs to their private counterparts and use matching host sections. Do not publish real INIs, databases or credentials. `FACE_ZOOM = False` and `SKIP_TEXT_ONLY = False` are conservative display defaults. Enable either explicitly on a display after reviewing detection results. The Image review menu permits a Keep override for text-only photos. Face-centered zoom falls back to centered zoom when no valid face bounds exist. Debug overlay controls are diagnostic, not detector inputs.

On the scanner, `FLAG_TEXT_ONLY = False` is the optional local OCR switch; `TEXT_SCAN_LIMIT = 48`, `TEXT_SCAN_LANGUAGE = eng`, `TEXT_OCR_EXECUTABLE = tesseract` control bounded OCR. `FACE_SCAN_MODEL = None` disables local face scanning; configure a verified YuNet ONNX model with OpenCV and NumPy to enable it. `FACE_SCAN_LIMIT = 96` bounds face work. A verified model hash is part of cache validity. The OCR engine and language-data identity are part of portable OCR recipes; equal image sizes alone do not make results reusable. Use the same manual orientation and mirror metadata when comparing portable results. Local scanner switches are distinct from separately deployed scheduled producer and receiver settings. Avoid enabling expensive independent scans on all receivers just because the example lists the options.

`DATABASE_JOURNAL_MODE = DELETE` remains the creation default; WAL is opt-in per host for new local catalogs only. Existing database mode is not silently converted. Keep the existing scan/restore/operation interlocks. Do not run migrations or recovery against an unverified mount or a shared network database.

For an explicit local backfill (not the scheduled fleet producer), run from the checkout with the intended Python and configured scanner INI:

```bash
python3 bulk-detection.py --limit 100
# Apply completed pairs only after reviewing the initial run:
python3 bulk-detection.py --limit 100 --apply
```

The first command can write a private detection checkpoint and perform inference; it does not apply to the photo catalog. This is not a dry run of an installer. The second can apply local automatic caches. Back up the catalog first, run outside synchronization windows, and do not use it as a substitute for fleet recovery.

## Fleet deployment (separately provisioned)

The verified fleet uses a dedicated producer, a local receiver on each Pi, and a desktop recovery role. The role-specific launchers use existing cron jobs; the desktop has its own recovery job every five minutes with periodic full-inventory evidence (about 15 minutes). Organizer scheduling is independent. The deployed controller, immutable runtime releases, checkpoint, delivery ledger and acknowledged baseline live in private state outside the repository. Deployment is not automatically enabled by the public INI examples or by checking out a release. The deployment-specific installation increments and private manifests must be retained for this fleet; the public repository alone is not a complete fleet bootstrap. Do not manually edit a live content-addressed release or change a publication cursor to skip work.

A portable detection pair binds both components to content SHA-256, orientation and recipe. Receivers validate the local binding, preserve already-current results, and defer mismatches or unavailable files. The producer uses an attempt-number checkpoint and normal publisher; the delivery ledger is distinct from the metadata synchronization transport. Preserve both ledgers, the seed and the immutable acknowledged baseline. Recovery replays compatible baseline entries without redoing inference, then consumes newer results. A consumer may have no visible pending batches because a remote publication has not yet reached its local mount. Verify the named batch and its receipt on each receiver before claiming fleet-wide acknowledgment.

## Missing files, relocation and retention

On the provisioned desktop, full inventory includes a missing-file audit. Automated cleanup is conservative: repeated independent observations, a fresh remote inventory, no plausible move, bounded deletions and a verified full backup are required. Sync-enabled catalogs are protected against general automatic row deletion; historical relocation needs separately reviewed evidence and coordination. A verified relocation receipt binds the old path, original row and content to the new location; ambiguous rows or conflicting metadata defer. Keep unrelated pending synchronization messages and manual display history intact. Do not copy a database from another host over the active catalog.

The verified desktop retention policy prunes only eligible, verified completed backups and explicitly marked log-only workspaces on a daily interval, with minimum retained counts and deletion caps. Unmarked workspaces, historical baselines, bulk backups, recovery state, and verification evidence remain protected. Retain the operation receipt and backup SHA-256; do not remove the only recovery copy. The live deployment's private policy manifest is authoritative.

## Troubleshooting

- **Unavailable image:** distinguish a missing path from a mount or permission failure. Compare the expected remote path and local file size and content. Same-length files may be corrupt. Check filesystem identity before touching a mount cache. Never upload an unverified local copy to replace a healthy remote original.
- **OCR timeout:** report the timeout separately from a negative classification. Retry a bounded targeted operation with compatible recipe; do not mark failed results current. Preserve a successful face result if OCR fails. The one-time extended timeout used during repair does not change normal scheduled OCR behavior.
- **Missing model:** locate or obtain a verified model by SHA-256. Do not change a model key merely to make old face results look current.
- **Stale or missing catalog row:** check the file and the catalog separately. Preserve manual metadata, display history, pending sync messages and existing valid results. Do not infer identity from a matching filename alone.
- **Database contention:** use the existing interlocks; defer when busy. A failed run must not be represented as complete. Inspect runtime and recovery logs, not just cron invocations. Keep the existing synchronization log format.
- **Notifications:** a readable Pushover configuration is not proof of delivery. Verify delivery separately with an explicitly approved test; do not include secrets in a release.

## Verification and release

Use the existing shared CI scripts from an isolated checkout: `ci/verify_python.bash` (including coverage gates, no skipped application tests and checksum-pinned Pushover fixture) and `ci/verify_javascript.bash` (clean npm install and audit; never run on a deployed webserver). Check dependencies and source supply-chain policy. Keep the Source Monitor and Pushover dependencies from their maintained upstream repositories. Review the exact tested source manifest before staging. GitHub and GitLab CI must pass for the exact commit before tagging. Do not publish private INIs, photo names or checksums, host reports, backups, transport paths, credentials or local deployment archives.

See [DETECT-6.md](DETECT-6.md) for the recorded verification and remaining release gates. A healthy stamp inventory is not a full content or storage-health audit, and does not certify every photo is decodable. A generated web-preview image may be excluded from a one-time residual review; this does not change ordinary scanning behavior.
