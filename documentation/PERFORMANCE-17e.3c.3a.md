# Phase 17e.3c.3a — Isolate webserver integration tests

## Motivation

On framepi5 (Pi 5, Node 20.19.2, Express 4.22.3), 20 of 21 JavaScript
regressions passed while the production display was running. The navigation
integration test received HTTP 500 where it expected 404. The old test used
port 8000 for both the disposable child and HTTP readiness polling, so a
production listener could answer the test's requests. The observed failure
alone does not prove that a port collision caused that HTTP response.

## Changes

- Only test files and this document change; production frameweb.js and its
  configured port 8000 are unchanged.
- A disposable child loads Express and intercepts its application.listen
  method before loading the actual production entry point. It requires a
  private IPC channel, accepts only the expected production listen call,
  substitutes port 0 on 127.0.0.1, and announces its bound port over IPC.
- The navigation test never probes port 8000, rejects a readiness announcement
  for that port, rejects redirects, and uses bounded readiness and HTTP
  request deadlines. The child announces its listener again after restart;
  the OS may reuse an ephemeral port. Commands are captured from the child's
  private stdout, and state inputs use its private stdin. Logs and images
  are kept in an OS temporary directory. The child exits on IPC disconnect.
- All existing navigation and power-control assertions remain. The test
  reports route names and the isolated listener's PID/port, checks the new
  helper is not publicly served, waits for child closure, and removes its
  temporary files. No actual reboot or shutdown command is executed.
- A new harness regression uses real Node HTTP sockets without Express and
  checks that unexpected listen arguments are rejected, both startup and
  repeat startup bind to loopback on an OS-selected port, and the readiness
  announcements match the actual listeners.

## Local verification

Node 22.16.0: syntax checks passed for all three changed JavaScript files.
All 21 tests not requiring Express passed (including the new harness test).
The new harness test also passed with a local sentinel listening on port
8000; the sentinel received zero requests. This sentinel test exercised the
listener interception, not the full Express navigation integration.
The complete navigation test could not execute its HTTP assertions because
Express 4.22.3 is not installed in the local reconstruction and npm dependency
retrieval timed out. It failed safely on child startup without announcing a
listener. Strict JavaScript coverage and Node 20 integration are unverified.
No production Python or JavaScript source changes; Python suite not rerun.

## Acceptance on deployment hosts

- clevo: install the incremental archive, verify checksums, run the complete
  strict JavaScript coverage script (22 tests, 100% production coverage).
- framepi5: allow rclone to expose the synchronized test files, verify their
  checksums, and run all 22 JavaScript tests with the live display left running.
  Record port 8000 listener details before and after using ss, without sending
  HTTP requests to it. Node 20 does not support the strict coverage flags;
  its regression result is sufficient for this platform compatibility check.
- raspad (Pi 4): display only; no Node tests needed.
- raspad5 (Pi 5): separate host; its webserver role is not yet established and
  this increment does not run tests on it.

Retain the existing 100% production JavaScript coverage gate on clevo. No
package upgrades, Git operations on Pi hosts, or production restarts required.
