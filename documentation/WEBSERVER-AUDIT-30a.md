# Phase 30a — Web server audit

Audit only: no production or dependency changes. Baseline: 324 tests passed in 4.451s; 2944 statements and 790 branches, none missed. Both JavaScript files pass Node 22.16.0 syntax checks.

## Dependencies
Five directly imported npm packages: express, express-http-proxy, glob, http-terminator, simple-node-logger. Native fs and readline need no installation. Eleven removal candidates: events, http, http-proxy, https-proxy-agent, node-events, node-fetch, request, request-fetch, rtsp-ffmpeg, socket.io, urllib. Retain any needed transitively through npm resolution. Browser HTML loads jQuery, Popper and Bootstrap from CDNs, not Socket.IO. User's npm ci installed 205 packages and reported 25 vulnerabilities (3 critical, 12 high, 7 moderate, 3 low). Detailed advisory chains not available; obtain npm audit --json locally. Do not force upgrades.

## Findings and priorities
- High: unauthenticated state-changing GET routes and log access; restrict network exposure, design authentication and CSRF protection before changing protocol. Static middleware serves entire working directory; use explicit public asset allowlist.
- High: browser inserts group/person names, filename and other state via .html(); use text insertion for data. HTML escaping is not URL encoding; use URLSearchParams and test special characters. Sanitized IDs may collide; labels reference unsanitized IDs.
- Correctness: browser calls /noop and /reboot, Python dispatch supports both, but Node routes omit both. Add regression tests and routes with appropriate authorization.
- Correctness: curImageRoute catch references block-scoped curImageFile; stream errors are asynchronous and not caught by try/catch. logRoute also lacks stream error handling. Prefer sendFile with controlled errors.
- Correctness: uptime day calculation wraps at calendar month boundaries; use elapsed milliseconds. remainingSecs has unused parameters and 32-bit truncation.
- Reliability: terminate() and server.close() are invoked independently; await a single shutdown operation, guard repeated requests, handle stdin EOF and signals. Test restart and shutdown.
- Protocol: array parsing strips quotes/brackets and splits commas, empty arrays become ['']; validate state keys/types and consider compatible structured JSON migration. Browser control responses represent state before Python processes command; polling reconciles eventually.
- Configuration: WEB_DIR glob returns an array coerced into a path; Python concatenates trailing slash. Resolve project-relative paths while retaining explicit override. Camera target and port are hard-coded; make configurable without changing defaults.
- Logging: cleanLogs uses undeclared file variable, ignores unlink errors and runs before logger initialization. Ensure sorted retention and safe matching. Replace bespoke basename/dirname with node:path.
- Browser: undeclared response/start/end/filename/rotate variables, truthiness checks on indexOf results, delayed event registration and selection restoration, obsolete commented code. Use explicit declarations, safe parsing and deterministic event handling.
- Tests: npm test is placeholder. Add native node:test tests for state parsing, routes, shutdown, log retention, browser behavior and Python interoperability. Keep Python coverage unchanged; JavaScript coverage not measured.

## Sequence
30b remove unused direct dependencies and regenerate lockfile; 30c replace deprecated/avoidable dependencies; 30d upgrade retained dependencies and audit; 30e simplify server; 30f paths/configuration; 30g HTTP security/correctness; 30h protocol/lifecycle; 30i server tests and coverage; 30j browser cleanup; 30k integrate tests; 30l regression. Security findings should be addressed before any untrusted network deployment. No live browser, camera, npm audit or runtime server tests performed in this audit.
