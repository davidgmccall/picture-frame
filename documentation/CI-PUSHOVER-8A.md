# Phase 8a — Mandatory Pushover integration in CI

## Scope

Both GitHub Actions and GitLab CI use the same application test runner,
`python -m coverage run -m ci.application_tests`. The existing runtime,
application tests, dependency locks, deployment coverage and JavaScript jobs
are unchanged. Ordinary local `unittest discover -s tests` remains available;
its optional Pushover tests may skip when no source is configured.

## Pinned test backend

- Repository: https://github.com/davidgmccall/pushover
- Release: v1.1.0
- Commit: `e6696c496234ff406dfc3c00e55b8ad83a333630`
- `pushover.py` Git blob: `221103fd826e9ec2a9c0503234ec7bfc50b6ff53`
- `pushover.py` SHA-256: `172cf6438491122bf3fd584401a940ce54153780e666245879f42fa8867960ad`

The runner fetches only the exact commit's raw source over HTTPS, rejects
redirects, uses a 30-second network-operation timeout and a 128 KiB size
limit, and verifies the SHA-256 before tests can import the source. A missing,
changed or unavailable source fails the job. The verified bytes are written
into a temporary directory for the run, then removed; Pushover is not installed.
The integration tests retain fake credentials, isolated storage and patched
network operations, so no live Pushover delivery is attempted.

An exact offline copy can be supplied using `--pushover-source /path/to/pushover.py`.
The same verification applies to either source. The phase installer uses the
previously verified source and MIT license bundled outside the repository.
CI itself uses the pinned HTTPS URL, not a local installation or ambient
PUSHOVER_TEST_SOURCE variable. No repository credentials are required.

## Verification gate

The runner checks discovery of all four Pushover integration tests, runs the
full application suite, and fails on any test failures or skips. CI does not
hard-code the overall application test count so future additions do not require
workflow edits. The phase-specific installer still requires 552 tests with no
skips and 100% Python statement/branch coverage, independent deployment
coverage and JavaScript coverage. Four new CI unit tests cover verified and
rejected sources, download failures, missing tests, temporary-file cleanup,
and failure/skip handling. The existing 18 CI tests remain required.

## Local evidence and remaining checks

22 CI unit tests passed, four actual Pushover integration tests passed, and
CI dependency and supply-chain checks passed. Both workflow YAML files parsed.
The full local application run under the new runner reached the public-launcher
bytecode-isolation test and timed out, as in previous phases; the complete
application suite and coverage, deployment checks, and actual Ruff/Radon remain
required on the target machine. Hosted GitHub/GitLab execution and the raw URL
fetch have not been exercised locally. The pinned source identity was checked
against the GitHub connector at the exact commit. No live delivery or physical
Pi behavior is claimed.
