# Phase 17e.3c.3 — Portable regression fixtures

## Findings on RasPad

The user runs Raspberry Pi source trees from Dropbox through rclone mounts, without Git checkouts. RasPad does not run the web server; framepi5 does. The RasPad Python 3.13.5 / Pillow 11.1.0 regression log recorded 441 tests, four failures, five errors and one skip. All five bytecode fixture setup errors originated in `shutil.copy2` attempting `os.listxattr` on the mounted source. Source contents passed checksum verification. Four source-watch assertions expected a restart despite an unavailable Node executable; the real Node server test was skipped.

## Test-only changes

- Copy the entry point and launcher with `shutil.copyfile`; set executable mode explicitly for the disposable launcher. Preserve the corrupt-bytecode reproduction and all original restart assertions.
- Mock Node discovery and subprocess invocation in the source-watch unit tests that require JavaScript validation, including unavailable-node and timeout recovery, invalid syntax and successful validation. Assert the expected validation command and failure diagnostics.
- Add a real Node syntax-rejection/recovery integration test, skipped only if Node cannot be found. The existing real Node server integration test retains its same prerequisite.

No runtime source or configuration changes. No requirement to install Node on RasPad. A separate production concern remains: `SourceWatch` monitors bundled `webserver` files even if startup passes `web_dir=None`, and JS validation without Node can defer a combined Python/web restart batch. Investigate host-aware monitoring separately; do not bypass JavaScript validation on web-serving hosts.

## Local verification

Reconstructed Phase 17e.3c.2 tree, Python 3.13.5, Node v22.16.0 when available, offline Pushover and source-monitor dependency fixtures. With Node available: 442 tests passed, no skips (23.750 s). With Node absent from PATH: 442 tests run, 440 passed, two real Node integration tests skipped (23.346 s). Both runs: 3,478 statements and 972 branches, zero misses, 100% coverage. The Node-absent test is a local simulation, not a RasPad run. The rclone xattr failure was diagnosed from the supplied log; the fix avoids copying those attributes rather than modifying the mount. No local JavaScript suite rerun because JavaScript files are unchanged.

## Deployment

Extract the incremental archive on clevo only, check old/new hashes, let the source sync reach Raspberry Pi rclone mounts, then verify checksums and run tests directly on each Pi without Git. Use a local temporary copy of the synchronized Pushover source for offline tests; this does not establish equivalence to its release tag. On RasPad expect two real Node integration skips if Node remains unavailable. On framepi5 with Node available expect zero such skips, and run web JavaScript tests separately when its Node dependencies are installed. Do not change web-server settings to run these tests.
