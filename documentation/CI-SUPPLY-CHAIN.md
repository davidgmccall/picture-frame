# CI supply-chain hardening

## Changes

The GitHub test workflow now pins all four action repositories by full commit
SHA, resolved from the existing major-version references using the upstream
GitHub commit API. The `# v5` and `# v6` comments describe those references,
not an independently verified patch release number. Dependabot checks the
GitHub Actions ecosystem weekly; review updates before merging them.

| Action | Previous ref | Resolved commit |
| --- | --- | --- |
| actions/checkout | v5 | `fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09` |
| actions/setup-python | v6 | `ece7cb06caefa5fff74198d8649806c4678c61a1` |
| actions/setup-node | v5 | `a0853c24544627f65ddf259abe73b1d18a591444` |
| actions/upload-artifact | v5 | `330a01c490aca151604b8cf639adc76d48f6c5d4` |

Both GitHub jobs retain `contents: read`, disable checkout credential
persistence, use the Ubuntu 24.04 runner family (not an immutable image),
and have 20-minute timeouts. The workflow continues to run on `push` and
`pull_request`, not `pull_request_target`. No private INIs or tokens are
needed by the tests. Artifacts have 14-day retention on both platforms.

Both CI providers install core and test Python dependencies using pip's
isolated mode, the explicit public PyPI index and `--only-binary=:all:`.
The checksum-pinned Source Monitor direct wheel remains unchanged. This
avoids source builds for this dependency set but does not establish trust in
all wheel contents. `pip check` is required. The pip installation report and
package inventory are artifacts for dependency resolution review. Neither is
a hash-locked requirements file; the report lists newly installed packages.
The optional scanning, hardware and messaging dependency sets are unchanged.

The JavaScript jobs use `npm ci --ignore-scripts --no-audit --no-fund`,
verify Express resolution, and run the original coverage gate followed by
`npm audit --audit-level=low --json`. Audit findings or network errors fail
the job; there is no `|| true` or `continue-on-error`. The JSON audit report
is retained alongside coverage. Both providers preserve pipe failure status.
The existing GitLab SAST and secret-detection templates are unchanged.

All three coverage gates and the shell deployment tests remain mandatory.
No application, deployment, test or dependency manifest files are changed.

## Remaining reproducibility work

* GitLab still uses `python:3.13-bookworm` and `node:22-bookworm`. Obtain the
  current official image index digests from the registry, confirm the image
  architectures and security posture, then pin the names with `@sha256:...`.
  For a host with Docker Buildx, `docker buildx imagetools inspect
  docker.io/library/python:3.13-bookworm` and the equivalent Node command
  report the index digest. Do not use a layer or configuration digest.
* Python versions and transitive dependencies are not fully locked. Review
  the CI Python 3.13 package inventory and install report, generate a
  wheel-hash lock in a clean compatible environment and verify a fresh
  install with `pip --require-hashes` before switching CI. Do not reuse a
  Python 3.14 or ARM-only wheel lock for x86_64 Python 3.13 CI. The existing
  Source Monitor URL hash must be preserved. Keep runtime installation
  requirements portable for Raspberry Pi users.
* The npm lockfile contains 74 resolved packages, all with HTTPS npm registry
  URLs and integrity metadata. Four existing nested Express dependencies
  (`array-flatten`, `cookie-signature`, `methods`, `utils-merge`) have legacy
  SHA-1 integrity entries; the other 70 use SHA-512. Replace legacy integrity
  values only after obtaining and verifying the exact registry tarballs;
  do not invent stronger hashes or change versions to manufacture a result.
* Python vulnerability and working-tree credential scans remain separate
  audit steps, using the established isolated pip-audit environment and a
  trusted Gitleaks installation. The existing GitLab security templates
  are not a guarantee of blocking on every finding or a container scan.
* OS packages, GitHub runner images, runtime minor-version selectors and
  GitLab included templates still receive upstream updates. Immutable action
  and future image pins require periodic security review.

## Verification

Parse all YAML files and check workflow syntax with actionlint if available.
Review the GitLab merged configuration using its CI Lint interface. Confirm
all four action SHAs resolve in their upstream repositories. After staging
only intended files and passing local regression and credential scans, push
to both remotes and verify both pipelines, all coverage artifacts and the
npm audit report. Do not treat local YAML checks as hosted CI verification.

In the increment's test environment, registry DNS was unavailable, so a
fresh wheel installation, npm audit, and container image pull could not be
verified. Image digests and Python locks are deliberately not guessed.
