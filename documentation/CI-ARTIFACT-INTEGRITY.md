# CI supply-chain hardening — Phase 3

## Scope

Preserve existing package versions, Python wheel locks, action commit pins and
coverage gates. Upgrade the four legacy Express transitive npm integrity fields
(array-flatten 1.1.1, cookie-signature 1.0.6, methods 1.1.2, utils-merge 1.0.1)
from SHA-1 to SHA-512. Pin the two explicit GitLab test-job images by their
official multi-platform index digests. GitLab's included security template
images and apt package versions are outside this pinning scope.

## Generate and verify on clevo

The generator uses Python's standard library; Docker is not needed. It downloads
only legacy tarballs from the existing HTTPS npm registry URLs, verifies each
old hash, and calculates SHA-512 over the same bytes. For the two Docker Hub
images it obtains anonymous pull tokens, verifies the exact index bytes against
the registry's SHA-256 header, checks for a Linux amd64 descriptor, and retrieves
the same index by digest. It does not download container layers. It calculates
both output files before writing either; registry failures leave them unchanged.
Writes are not a cross-file transaction. Already upgraded hashes and already
pinned images are preserved; refreshing an image requires deliberately removing
its digest and running generation again, reviewing the change and rerunning CI.

Run from the project root:

```bash
python3 -m unittest discover -s ci -p 'test_*.py' -v
python3 ci/supply_chain.py generate
python3 ci/supply_chain.py check
(cd webserver && npm ci --ignore-scripts --no-audit --no-fund && npm run coverage && npm audit --audit-level=low)
git diff --check
git diff -- webserver/package-lock.json .gitlab-ci.yml .github/workflows/tests.yml
```

Review four integrity-only replacements in the npm lock and two image digests
in GitLab CI. Both Python CI jobs enforce the offline integrity policy; the
check validates hash/pin syntax and the expected registry origins, not remote
artifact authenticity. npm verifies the hashes at installation. GitLab verifies
image digests when pulling. This does not lock mutable apt dependencies,
GitLab-managed templates or GitHub hosted runner images.

The migration is incomplete until actual registry generation succeeds. Do not
push before that step. The testing environment could not resolve registry DNS;
fixture-based tests, YAML parsing and failed-fetch preservation were verified,
not actual registry outputs or hosted pipeline execution.

## Workflow lint

Run actionlint from the repository root. The official Linux amd64 v1.7.12
release archive SHA-256 is
`8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8`.
Source: https://github.com/rhysd/actionlint/releases/tag/v1.7.12
Verify the archive before extracting the executable. Keep local tools outside
the repository. actionlint checks GitHub workflows, not GitLab CI semantics.
Use GitLab CI Lint and hosted CI to validate the GitLab configuration.
