# CI dependency reproducibility — phase 2

This increment requires two reviewed, checked-in lockfiles before CI can run:
`requirements-ci.lock` (application plus test dependencies) and
`requirements-audit.lock` (pip-audit and its dependencies). No lock is fabricated
when registry access is unavailable. Generate and review both on a connected
Linux x86_64 CPython 3.13 machine **before staging or pushing this increment**.
The portable runtime requirements and optional Pi dependencies are unchanged.

## Generate and verify

From the repository root, with CPython 3.13 on Linux x86_64 (prefer Debian
Bookworm or a compatible environment):

```bash
python3.13 -m unittest discover -s ci -p 'test_*.py' -v
python3.13 ci/dependencies.py generate
python3.13 ci/dependencies.py check
```

If Python 3.13 is not installed locally, and Docker is available, use the
same Python image family as GitLab (the tag is still mutable at this stage):

```bash
docker run --rm --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/work" -w /work python:3.13-bookworm \
  python ci/dependencies.py generate
```

The generator resolves each input set using pip's installation report with
`--dry-run --ignore-installed --only-binary=:all:`. It accepts SHA-256 wheel
metadata from the public PyPI wheel host and the exact checksum-pinned Source
Monitor release URL in `requirements.txt`. It validates the target and the
current direct dependency set, rejects yanked packages and unexpected direct
URLs, and writes exact versions and hashes. Changes to the direct dependency
set require reviewing the validator as well as regenerating the locks. Pip
then performs fresh hash-checked installs in separate disposable environments,
runs `pip check` and audits both sets. The candidate locks are copied to the
repository only after these operations succeed. Review the versions, hashes,
and `ci-reports/` before committing. No automatic regeneration occurs in CI.
A lock is specific to Linux x86_64 Python 3.13 and the selected compatible
wheels; both hosted runners must still pass actual installation. Do not
reuse these files as Raspberry Pi or Python 3.14 runtime requirements.

Both hosted Python jobs validate lock syntax and the input fingerprint, create
an isolated test venv, install using `--require-hashes --only-binary=:all:`,
run `pip check`, then audit the pinned versions with a separately installed,
hash-locked auditor. The audit requires exact pinned requirements, disables
pip dependency resolution, uses the public PyPI advisory service, and fails
on a nonzero audit exit, a missing report, skipped packages, any vulnerabilities,
or a report that does not match the expected package/version set. Reports and
installation inventories are retained for review. The existing three coverage
gates and deployment integration tests are unchanged. `ci/test_dependencies.py`
checks the lock/report validator separately from application coverage.

`dgm-source-monitor` is intentionally excluded from the PyPI advisory query;
its exact release wheel hash is required for installation, but its source and
security posture need independent review. No general vulnerability exclusion
is used. The initial pip/venv bootstrap and OS packages are not hash-locked or
covered by these lock-based audits. The audit itself does not prove the absence
of malicious code or unreported vulnerabilities. Pinning a single compatible
wheel per dependency is not a cross-platform lock. Review refreshed locks
periodically and when requirements or advisories change.

## Remaining work

Verify generated locks on both actual hosted runners before declaring this
phase green. GitLab container index digests, apt package reproducibility and
four legacy npm SHA-1 entries remain separate follow-up tasks. The generation
environment for this increment could not contact the package registries;
there are no generated locks or successful live registry audit claims in
this archive. Do not publish the workflow changes without both lockfiles.
