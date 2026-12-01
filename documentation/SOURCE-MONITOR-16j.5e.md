# Phase 16j.5e — Picture-frame restart safety

Prerequisite: apply Phase 16j.5d; repository baseline HEAD is
`84959fb6057d48424376c321e7e5b6bc1499fef0` before the incremental changes.
No dependency, release version, or JavaScript source changes.

## Preflight

Before an automatic restart, retain the complete cross-root change batch until
all changed paths pass validation. Compile Python bytes in memory without
importing source or writing bytecode. Check the active adjacent INI using the
existing typed configuration and messaging-recipient validators; bypass the
parser's environment export during this check. Validate JSON objects before
checking changed JavaScript with Node's `--check` (two-second timeout per file,
no shell or NODE_OPTIONS, output suppressed). Check HTML/CSS for readable UTF-8.
Reject missing root files, missing package initializers and missing selected web
files; allow intentional removal of other nested Python modules. Reject symlink
substitution and nonregular files. Scan or validation failures defer restart;
retry after another settling period with the entire pending batch. Diagnostics
include filenames and exception classes, not configuration values or source text.
Observation-only mode does not perform restart validation.

The preflight is deliberately limited to changed monitored files: it does not
prove imports, cross-file compatibility, HTML/CSS semantics, Node dependency
installation, or future successful startup. The filesystem must be trusted;
concurrent writes between validation and exec remain possible. INI interpolation
uses the running process's environment, which may differ from a clean launch.
Node validation runs on the GUI thread only on settled changed JS batches; a
missing Node executable conservatively blocks such a restart even if the
bundled web server is not currently enabled. The metadata-only detection limits
of Source Monitor 1.0.0 remain unchanged.

## Cleanup and process replacement

Worker and import-worker join helpers return whether tracked workers stopped
within the existing bounded grace periods. Both manual and automatic restart
abort process replacement if worker joins fail or web server termination raises.
Other cleanup still runs; notification errors are nonfatal. An aborted restart
logs and notifies cancellation, cancels the display poll and exits the GUI rather
than leaving a frozen display. This is intentionally fail-closed, not an automatic
retry or service supervisor; a user or external service may have to relaunch it.
Normal quit/reboot/shutdown retain best-effort behavior. Successful restart still
uses the existing interpreter, absolute entry point and original arguments.

## Verification

Reconstructed Phase 16j.5d tree, Python 3.13.5, installed Source Monitor 1.0.0:
411 discovered Python tests (407 passed, 4 existing opt-in Pushover skips),
3,401 statements and 948 branches, 100% statement and branch coverage.
21 targeted source-watch tests passed. Real isolated process replacement test
exercises production Display.restart with a real cooperative worker and real
child server, checks worker completion, server reaping, unchanged PID and
preserved arguments from a different cwd. No real GUI, hardware or notifications.
JavaScript files unchanged; rerun JavaScript suite in the target checkout with
its installed npm dependencies. Live GUI and Raspberry Pi behavior not tested here.
