# Phase 16j.5b — Picture-frame source observation

Baseline commit: `84959fb6057d48424376c321e7e5b6bc1499fef0`, with
Phase 16j.5a applied. This increment uses Source Monitor v1.0.0 and does
not change the dependency pin, Node code, or restart/shutdown routines.

## Scope

- Adjacent `picture-frame.py`, `picturesDB5.py`, and active `picture-frame.ini`.
- Python modules in `pictureframe`, `envconfigparser`, `openweather`,
  `tkdialogs` and `unbuflogger` (including nested modules).
- Bundled `webserver/` if present and the active configured `WEB_DIR` if
  different, identified by resolved directory paths. Only explicit root
  files `frame.js`, `frameweb.js`, `rolling-log.js`, `server-config.js`,
  `frame.html`, `frame.css`, `package.json` and `package-lock.json` are watched.
- No arbitrary root Python files, private Pushover configuration, tests,
  benchmarks, photos, databases, generated thumbnails, logs, dependency
  directories or symlink entries. `picturesDB5.ini` is read only by the
  separately invoked database scanner, not the frame runtime, so is excluded.
  No scanning of installed packages or editable external dependency trees yet.

## Lifecycle

A dedicated Tk callback starts with a baseline immediately before mainloop,
then polls every five seconds regardless of playback state. Each root uses
SourceMonitor with zero internal settling; the adapter retains all observed
changes and reports a single sorted batch after ten seconds without a new
observed change. A scan error resets the shared quiet interval and retains
pending changes. Only relative file names and exception types are logged,
not file contents. Cancellation on normal and exceptional mainloop exit is
independent of the display polling timer. This phase deliberately has no
restart action, notification, validation, or installation behavior. A
transient change observed by a scan may be logged even if reverted later.

Limitations: polling is metadata-based; same-metadata or between-scan edits
may be missed. The baseline does not cover changes before monitoring starts.
Symlinked files are not followed; their targets may be outside the monitored
roots. A missing bundled web root at startup is not added later. Web package
manifest changes do not install Node dependencies. Real GUI and hardware
verification, validation of modified sources, automatic restart and editable
dependency monitoring remain subsequent work.

## Regression verification

Reconstructed checkout on Python 3.13.5 with release Source Monitor source
on PYTHONPATH: 392 tests, 4 existing opt-in Pushover skips; 3,288 statements
and 900 branches, no missed statements or branches. The adapter has 63
statements and 18 branches, fully covered. Seven additional tests include
six focused adapter tests and one startup integration test. Core baseline
file hashes, including openweather/client.py, match the hosted commit.
Python 3.14.4 reports fewer statements in openweather/client.py; expected
local total on that interpreter is 3,281 statements and 900 branches.
JavaScript sources unchanged; JavaScript tests were not rerun in this
reconstruction because Express is not installed. Run the existing local
JavaScript coverage suite before advancing. No actual GUI, hardware,
notifications or application process replacement was performed.
