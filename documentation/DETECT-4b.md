# DETECT-4b — Controlled local bulk scanner

Prerequisites: the verified DEBUG-1b and DETECT-1 through DETECT-4a increments.
The existing production scanner and synchronization protocol are unchanged.

Run from the repository root with the same Python used by picture-frame:

```bash
nice -n 10 "$HOME/.local/python3/bin/python3" -u bulk-detection.py --limit 100 --apply
```

The driver resolves the effective `picturesDB5.ini` settings using the current
hostname, including `[DEFAULT]` and existing explicit overrides. `FRAME_DB`
and `LOCAL_DIR` must identify the existing local catalog and photo directory.
`FACE_SCAN_MODEL` is required; the path is relative to the repository unless
absolute. `TEXT_OCR_EXECUTABLE` defaults to `tesseract`, and
`TEXT_SCAN_LANGUAGE` to `eng`. Invoking this explicit driver requests both
analyses even if scheduled OCR is disabled. No INI files are modified.

`--limit` is a bound of 1–1000 pending attempts **per detector**, and also a
bound on newly applied pairs. Default: 100. The detector schedules are
independent: if resumed from different checkpoints, they may analyze different
photos. Begin on clevo with 100 and the display stopped for stable recent-photo
ordering. `--apply` is required for live catalog writes; omit it for analysis
and checkpointing only. The driver uses the same canonical scanner process lock
as the scheduled scan, so a concurrent scheduled scan will defer. Ctrl-C is
safe: previously committed checkpoint and catalog transactions survive; rerun
with the same settings to resume. No SQLite journal mode is changed.

The OCR recipe hashes the executable and configured traineddata files and
includes the reported engine version. The face recipe includes the loaded
YuNet model digest. Both detectors use the same orientation as the display.
Failed or unreadable analysis is deferred, not treated as a negative detection.
Every completed analysis is checkpointed under
`${XDG_STATE_HOME:-$HOME/.local/state}/picture-frame/detection/<catalog-key>/`.
No photo bytes or OCR transcripts are stored in the checkpoint.

With `--apply`, only complete, matching text and face records are considered.
The driver revalidates the image bytes and current orientation, reads raw pixel
dimensions, and rechecks the photo stamp and catalog row immediately before a
short transaction. It sets the dimension stamp, derived text flag and stamp,
face-group bounds and local face key atomically. Explicit fresh local analysis
may replace previous *automatic* flags. Show, Keep, manual rotation/mirror,
people, viewing history and manual-sync receipts are untouched. A valid
completed no-face result is stored as a non-null key with NULL bounds.

Output gives cache hits, pending attempts, completed and deferred results,
elapsed times, and catalog applied/duplicate/stale/unavailable counts, including
face-positive and text-only counts among accepted results. The display can be
restarted after this run to review recent photographs using the Debug menu.

Limitations: pilot only, not cron activation or all-host distribution. Older
completed pairs are revalidated while searching for up to `--limit` new catalog
updates, so repeated batches will eventually need a faster apply cursor before
a full-catalog run. A photo needs both results for local application in this
increment. File aliases, peer validation policy, text-cache invalidation after
orientation/recipe changes and automatic delivery remain DETECT-5 work. Do not
launch a whole-catalog loop until the pilot is verified. The actual model and
production photos are not part of the synthetic regression fixture.
