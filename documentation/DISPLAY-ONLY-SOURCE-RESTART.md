# Display-only automatic source restart

## Incident

On raspad5, the web server is intentionally disabled. After synchronizing the fullscreen update, the old source watcher repeatedly deferred restart with `frame.js (FileNotFoundError)`. A missing Node executable and a missing JavaScript file previously produced the same exception classification. The launcher can supply Source Monitor through `PYTHONPATH`; an unsuccessful standalone pip lookup does not establish that the running application lacks the dependency.

## Correction

`frameMain` already passes the effective web directory to `SourceWatch` only when the web server is enabled at startup. `SourceWatch` now respects that selection for the bundled web tree as well as the external deployment. Empty or None `web_dir` means display-only. Python, configuration, and detected editable dependency sources continue to be monitored. The selection is fixed for the current process; a changed configuration takes effect on restart. Enabling a web server still requires a functioning Node installation and valid deployment.

On enabled hosts, changed web sources continue to undergo existing file, JSON and Node syntax validation. A missing executable is reported explicitly as `Node executable not found on PATH`. Other validation failures report the affected absolute source path and exception class, without raw exception details that might contain private values. Consecutive identical validation failures are logged immediately and then at most once per 60 seconds; a different path or reason is logged immediately. The polling and validation retry schedule is unchanged. Scan failures retain their existing warning behavior.

## Verification

The reconstructed fullscreen baseline was verified against the reported checksums for the entry point, lifecycle and source watcher. The new tests cover disabled web monitoring with absent Node, ignored invalid web assets, continued rejection of invalid Python, distinction between missing source and missing executable, external web trees without a bundled directory, and repeat-warning rate limiting. Existing enabled-web tests explicitly select a web directory. Full headless regression: 482 tests, four existing optional skips, zero failures; 100% statement and branch coverage (3,578 statements, 1,008 branches in the isolated coverage configuration). Source watcher: 28 tests, 177 statements, 70 branches, all covered. The test environment uses the locally retrieved Source Monitor v1.0.0 source, not an installed wheel. The physical Pi and its launcher environment have not been tested here.

## Deployment

Apply this increment after the fullscreen startup increment. Existing processes retain the old watcher in memory. On raspad5, after the updated source arrives, manually restart picture-frame once using its normal local menu or launcher. Do not install Node or npm merely to support a display-only configuration. Confirm the latest startup is successful, then make a subsequent harmless Python source update on the shared checkout and verify automatic restart. A file timestamp touch alone may not propagate through Dropbox. Restore any temporary source change after the test; that restoration may trigger another restart. No private launcher, INI file, dependency lock or webserver source is included.
