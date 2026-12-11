# Phase 32f — Final regression baseline

Reconstructed Phase 31h full source and applied Phase 32a–32e archives in order. No production changes in this phase.

## Validation

- Python unittest discovery: 327 tests passed, 0 failures (4.342 seconds).
- Coverage using the project's .coveragerc: 2,944 statements, 790 branches, zero missing statements or partial branches; 100% coverage.
- Python compileall passed for the application and its packages.
- Node test suite: 18 passed, 1 failed because Express is not installed in the environment (navigation integration test).
- Syntax checks passed for frame.js and frameweb.js.
- Real browser, physical hardware and actual power commands were not tested.

## Cumulative cleanup

The documented Phase 32a baseline was 324 tests, 2,946 statements and 790 branches at 100% coverage. Phase 32 removed redundant fields and save operations, cleaned comments, simplified conditionals and audited obsolete INI entries. The optional INI cleanup was not applied here. No configuration or credential files are included in this update.

## Follow-up

Run the full Node suite locally with the installed dependencies (`cd webserver && npm test`). Verify normal display operation and web navigation on the target hardware. Prefer feature-driven changes or measured reliability/performance improvements over further cosmetic refactoring. Coverage does not establish correctness for real hardware or browser layout.
