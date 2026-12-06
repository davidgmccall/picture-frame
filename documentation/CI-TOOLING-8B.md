# Phase 8b — Independent CI tooling coverage

## Scope

No production application, dependency lock, CI Python tool, or application test
is changed. Add eight offline regression tests to the three existing CI test
modules and an independent branch-coverage gate shared by GitHub and GitLab.
Both workflows keep their pre-install CI checks and run the coverage gate after
installation of the reviewed dependencies, before application/deployment tests.

## Coverage

Measured with CPython 3.13.5 and coverage.py 7.13.3 locally:

| Tool | Baseline combined coverage | Statements | Branches | New coverage |
| --- | ---: | ---: | ---: | ---: |
| `ci/application_tests.py` | 97% | 59 | 12 | 100% |
| `ci/dependencies.py` | 61% | 166 | 38 | 100% |
| `ci/supply_chain.py` | 87% | 119 | 24 | 100% |
| Total | 76% | 344 | 74 | 100% |

CI unit tests: 22 to 30, no skips. Tests exercise actual CLI entry points,
resolver/install/audit command construction, isolated environments, audit report
verification, publication only after successful verification, input drift,
registry response size limits and redirect rejection. External processes and
network calls are simulated in these unit tests. The tests use disposable
fixtures and do not publish real dependency locks.

Run `bash ci/coverage_tooling.bash`. The script uses a private temporary coverage
data file and a separate configuration, rejects skipped tests and requires 100%
coverage of all three named modules. Output: `ci-reports/tooling/tests.log`,
`coverage.txt`, `coverage.xml`, and `html/`; existing CI artifact paths already
include `ci-reports/`. Application and deployment coverage are unchanged.

Negative checks in disposable fixtures verified the gate rejects both an uncovered
entry-point branch and a skipped test. The gate also preserved an existing
coverage-data sentinel. The four real offline Pushover tests and 39 SourceMonitor
tests passed locally with verified upstream source. Both CI dependency locks
and supply-chain checks passed; both workflow YAML files parsed successfully.

## Live and hosted verification

The target installer separately calls the unchanged `verified_source()` HTTPS
retrieval path and requires the pinned SHA-256 to match. The full application
suite uses the exact bundled upstream copy, independently verified by Git blob
and SHA-256. No live notification is sent. Local live retrieval was blocked by
DNS resolution; hosted pipelines are not yet verified. Full regression and static
checks remain mandatory on the target. A network failure is a verification
failure, not a reason to silently bypass the live check. Retain the installed
increment and rerun the verifier once connectivity is restored.
