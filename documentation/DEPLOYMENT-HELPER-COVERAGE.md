# Standalone deployment helper coverage

`deploy-webserver.py` is a separate entry point, invoked through the deployment
shell wrapper. The existing application coverage configuration did not measure
this standalone program. The coverage gate now also requires 100% statement and
branch coverage of the helper itself.

Run independently from the repository root:

```bash
bash tests/coverage_deployment.bash
```

The dedicated configuration in `tests/deployment.coveragerc` selects only the
helper, enables branch measurement and requires 100%. The script uses disposable
coverage data, leaving the application `.coverage` file untouched. The helper's
HTML report is written to `htmlcov/deployment/index.html`; the application report
remains at `htmlcov/index.html`. The local runner and both CI Python jobs execute
this gate after generating the ordinary application coverage report.

The nine new unittest methods use temporary source, destination and home
locations. They cover initial deployment, content updates, rollback, adoption of
identical files, file types, filtered assets, invalid paths and digests, damaged
backup data, pending transactions, staging cleanup, validation and snapshot race
failures, missing Node and CLI failure handling. The Node subprocess boundary is
mocked in these unit tests; the existing shell integration suite separately
exercises actual Node preflight, locking, forced interruptions and restart
integration. Both sets of tests remain required. Coverage is not a guarantee of
power-loss durability or protection against all noncooperating filesystem writers.

No production deployment code, configuration defaults or backup formats changed.

## Verification

- Standalone helper: 9 tests, 284 statements and 108 branches, 100% coverage.
- Application discovery: 459 tests, 4 existing optional skips, no failures,
  100% measured application coverage under the container interpreter.
- The application run used the previously retrieved tagged Source Monitor
  implementation; the installed wheel and actual CI jobs require local/remote
  verification. The full shell integration and JavaScript suites were not
  rerun for this tests-only increment; the preceding user log verified both.
