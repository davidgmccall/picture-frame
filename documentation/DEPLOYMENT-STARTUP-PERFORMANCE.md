# Deployment startup performance

## Scope and integrity

Optimize the unchanged deployment without introducing a persistent checksum
cache. The source is still independently fingerprinted before and after Node
validation, the destination is fully inventoried, and every regular dependency
file is hashed. All four native JavaScript syntax checks remain. Express
resolution/version checks, ownership checks, staging, rollback, locking and
backup retention remain in place. There is no npm call on an unchanged run.

- Combine Node identity and explicit destination configuration validation in a
  single subprocess (seven to six Node subprocesses on unchanged deployment).
- Get the dependency mode from the same opened file descriptor used for the
  checksum; eliminate a separate lstat and repeated relative path construction
  and per-directory sorting. Sorted JSON preserves the exact fingerprint format.
- Hash the source HTML once per source snapshot; index.html is the same source.
- Use the independently validated source snapshot's manifest and lockfile
  checksums for the dependency key; installation still verifies staged inputs.
- No manifest, marker or transaction format changes. No migration required.

## Local measurement

Linux x86_64, Python 3.13.5, Node 22.16.0. The disposable fixture used the
repository web assets with a synthetic 74-package dependency tree (879 regular
files), a minimal Express metadata/resolution fixture, and an existing manifest
created with the previous helper. No real production Express graph or hardware
was benchmarked in this environment.

Twenty warm-cache alternating samples of tree fingerprinting: median 25.62 ms
before and 17.25 ms after (32.7% lower); all results equal the old fingerprint.
Ten alternating end-to-end dry-run samples per version, after warmup: median
874.49 ms before, 864.35 ms after (1.2% lower); ranges 771.75–946.62 ms and
790.75–1070.24 ms. The wall-time result is noisy and not a demonstrated
significant improvement. Earlier exploratory samples also showed a modest
reduction, but real host measurements are needed. The helper invokes one fewer
Node process and avoids redundant file operations regardless of wall-time noise.

## Reproduce on target hosts

```bash
python3 -m benchmarks.benchmark_deployment --dest "$HOME/PicturesWeb" --runs 7
```

Use the actual configured external destination on each host. The script makes
read-only dry runs and requires `Changes: 0` every time. It does not apply,
install dependencies or prune backups; it disables Python bytecode writes for
child helper execution. It reports elapsed wall time, not GUI startup time.
Run before and after the update on the same current deployment, preferably
with minimal other activity. An already-current deployment is a prerequisite.

## Regression

The standalone coverage gate passed 14 tests, 459 statements and 172 branches,
all covered. Tests explicitly check legacy tree fingerprint compatibility,
mode sensitivity, one source HTML read, source key equivalence and the exact
native Node syntax-check count. The full application unit suite discovered
464 tests, with four existing optional skips and 100% measured coverage.
The integration tests exercise real offline npm fixtures and transaction recovery.
JavaScript production code was not changed; real production timing and Raspberry
Pi verification remain target-host tasks.
