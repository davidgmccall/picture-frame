# Phase 16j.5d — Editable shared dependency monitoring

Incremental update after 16j.5c. The standalone `dgm-source-monitor`
1.0.0 dependency and existing restart entry point remain unchanged.

## Scope

Discover the two known distributions using local PEP 610 `direct_url.json`
metadata. Only an explicit editable installation with a valid local file URL
is eligible. Ordinary installed wheels, missing packages, noneditable VCS
installations and malformed metadata do not add a watch root. The discovery
helper follows the implementation in Holiday Display phase 16j.4d.

- `dgm-pushover`: only `pushover.py` at the checkout root.
- `dgm-source-monitor`: Python files within the `source_monitor` package.
- The existing application, bundled web and deployed web roots are unchanged.
- Private Pushover credential files, unrelated root scripts, hidden paths,
  caches, tests and other ignored paths are not selected. Do not scan all of
  site-packages or arbitrary sibling repositories.

All roots use the same five-second polling interval and ten-second shared
settling window. Any observed change resets the shared window. An unsuccessful
scan defers restart until all roots recover and settle. The existing single
restart callback logs qualified changed filenames, not file contents, and
preserves `--no-auto-restart` and manual restart behavior. Metadata warnings
identify only the distribution. No new package installation is required.

## Verification

Five additional tests cover editable/noneditable/missing/malformed metadata,
local paths containing spaces, coordinated changes across all application and
shared roots, private-file exclusions and dependency scan recovery. Existing
watcher tests isolate dependency discovery from the developer environment.

Reconstructed checkout on Python 3.13.5 with the Source Monitor 1.0.0 source
available on PYTHONPATH: 13 targeted tests passed; 401 total regression tests
(4 existing optional Pushover skips), 3330 statements and 918 branches, zero
misses. Python 3.14.4 is expected to report 3323 statements and 918 branches
based on the previously verified seven-statement OpenWeather difference.
JavaScript files are unchanged; run the normal JavaScript suite locally.

## Remaining limitations

Metadata is trusted as local installed-package metadata. Monitoring is
metadata-based, not a content hash or sandbox. Discovery occurs at startup;
relaunch after changing installation mode. Python syntax, active configuration,
Node validation and strict cleanup before exec remain for the restart safety
phase. This update does not prove full live GUI or hardware restart behavior.
Stop the running application before extracting updates, or start with
`--no-auto-restart` during development until the safety phase is installed.
