# Phase 37e — JavaScript coverage measurement

Use `cd webserver && npm ci && npm run coverage` to run the native Node.js test runner and coverage report. The coverage script explicitly includes frame.js, frameweb.js, rolling-log.js and server-config.js; tests and dependencies are excluded. Missing Express produces a warning but does not hide test failures. No runtime code or dependencies changed. New production modules must be added to the coverage allowlist.

## Verified results

Node v22.16.0: 18 passed, 1 failed (HTTP navigation integration cannot load Express). Offline npm ci failed because vary was not cached. Full HTTP coverage remains unverified.

| Module | Line % | Branch % | Function % |
|---|---:|---:|---:|
| frame.js | 100 | 100 | 100 |
| frameweb.js | 19.61 | 50 | 0 |
| rolling-log.js | 100 | 100 | 100 |
| server-config.js | 100 | 100 | 100 |
| Total | 57.18 | 99.01 | 70.59 |

Native Node coverage reports lines, not statements. Browser tests use a simulated DOM. These figures are provisional until the integration test runs successfully.

Python: 356 tests passed in 4.819 seconds; 3133 statements and 848 branches, zero missed. Shell syntax check passed. Live GUI and benchmarks were not run.
