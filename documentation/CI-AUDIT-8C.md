# Phase 8c — CI consistency and release-readiness audit

## Findings and corrections

Both hosted providers require Python 3.13, reviewed wheel locks, dependency and
npm audits, pinned Pushover integration, independent tooling and deployment
coverage, application coverage and JavaScript coverage. They previously
maintained their post-install commands separately. The shared
`ci/verify_python.bash` and `ci/verify_javascript.bash` now implement those
commands once. Python logs (including shell gate regression tests, application
and deployment results) are collected under `ci-reports/verification/`;
JavaScript logs and audit JSON under `ci-reports/javascript/`. The dependency
inventory is now under `ci-reports/`, already ignored by Git. Both providers
retain always-upload artifacts for 14 days. The application Cobertura report
remains at `coverage.xml` for GitLab.

The independent Python tooling and deployment gates require a nonempty test
run with a clean `OK` result. JavaScript coverage requires Express, a successful
Node exit, a nonempty TAP summary and zero failed, cancelled, skipped or todo
tests in addition to the existing 100% line, branch and function thresholds.
The shared scripts use Bash pipefail so failed subprocesses cannot be hidden
by successful `tee` output. Offline shell regression scenarios cover those
failures and verify the shared scripts propagate failure, including npm audit
failure. These scenarios simulate command results; they are not a substitute
for the real suites. The release verifier runs the real Python and JavaScript
coverage gates as before. The hosted JavaScript runner additionally installs
from the npm lock and runs the live vulnerability audit; the local installer
intentionally does not replace the host's node_modules or invoke npm audit.

## Security and reproducibility review

Existing SHA-256 Python locks, SHA-512 npm integrity checks, official
GitLab image digests, GitHub action commit pins, checkout credential policy,
Pushover revision/digest, and GitLab security scanning templates are unchanged.
The local Phase 8b log verified the live Pushover download and all tests;
Phase 8c repeats those checks. Dependency lock consistency is not a live
vulnerability assessment. Hosted CI must run the actual Python and npm audits
before release. SourceMonitor and optional Pushover are not covered by PyPI's
vulnerability database; review their own repositories separately. OS packages,
GitHub runner images, and GitLab included security templates are not fully
reproducible. GitLab's Python job uses distro Node/npm; the dedicated JS job
uses Node 22, as does GitHub. No toolchain pin or lock changes are made here.

## Release hygiene and remaining work

The frozen candidate inventory contains no private INIs, local launcher,
SQLite catalogs, credential file extensions, bytecode, node_modules, virtual
environments, logs or generated coverage directories. The increment contains
only explicit changed source paths and this document; the outer verification
package excludes bytecode and contains only the verified Pushover source and
license, source manifests, scripts and reference files. This is a filename and
inventory review, not a secret scan of content or history. Before tagging,
review the staged changes and tracked tree (including deliberately ignored
files that might have been force-added), run fresh secret scans and live
vulnerability audits, commit reviewed files and confirm both hosted pipelines
on the identical commit. Do not distribute the local working tree directly.
No tag, commit, push, or release is performed by this increment.
