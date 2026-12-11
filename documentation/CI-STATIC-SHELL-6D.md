# CI static analysis — Phase 6d: shell scripts

## Scope and corrections

The Phase 6 audit reported two ShellCheck findings. Changes are restricted to
`picture-frame_test.bash` and `tests/test_deploy_webserver.bash`.

- SC2155: separate the host-specific `PYTHONPYCACHEPREFIX` assignment from its
  export, so `set -e` propagates a failing `hostname` command. On success the
  exported value is unchanged.
- SC2016: generate the literal `${HOME}/FramePhotosWeb/` fixture with an escaped
  dollar inside a double-quoted argument to `printf %s`. The application
  configuration parser, not the generating shell, expands the variable. The
  output bytes are identical to the former single-quoted format string.

No suppression, dependency, production Python/JavaScript, or private configuration
changes. No GUI or live production webserver launch was required for testing.

## Verification

Reconstructed the audited 199-file candidate using the 6a, 6b and 6c archives,
checking the available intermediate baseline SHA-256 manifests. Focused tests
used a temporary hostname executable and Python stub: exit 42 from hostname
propagates before Python runs; successful hostname exports the expected cache
prefix even with spaces in HOME. Both old and new printf commands produced
identical INI bytes. Both modified scripts passed `bash -n`.

Local Python 3.13.5 / Node 22.16.0: complete deployment shell integration
passed (offline fixture tarball, migration, rollback, interrupted recovery,
retention, startup/deployment integration, literal environment expansion, and
exec replacement). Application suite: 483 tests, 479 passed, 4 optional
Pushover skips, 3578 statements and 1008 branches with no misses or partial
branches. The deployment helper independently passed 15 tests, 463 statements
and 174 branches with 100% coverage. CI utilities passed 14 tests; supply-chain
integrity and whitespace checks passed.

ShellCheck is not installed in the local analysis environment. Run the existing
ShellCheck 0.11.0 on clevo across all six candidate shell scripts with `--norc`;
expect zero findings. Recheck the GitHub workflow using actionlint with that
ShellCheck executable. Local regression was not a repeat of the locked Python
3.13.18 environment; actual hosted CI, final dependency/secret audits, and
physical display verification remain outstanding. Repeat the full isolated
regression and candidate audits after subsequent changes.
