# CI maintainability phase 7f.4c — Deployment backup and recovery organization

Baseline: exact 205-file Phase 7f.4b candidate. Installed: 206 candidate files.

## Scope

Move thirteen functions for managed snapshot validation, backup storage, metadata
validation, inventory and retention into `pictureframe/deployment_backups.py`.
The FILES, ROOTS, OBSOLETE and BACKUPS_TO_KEEP constants move with the validation
policy. They remain single definitions; the facade imports FILES and ROOTS.
All thirteen function ASTs match the baseline. The facade retains `_create_backup`,
`finish`, `transition`, `_recover_pending`, staging ownership, state directory
checks and CLI dispatch. Backup publication order, format versions 1 and 2,
content hashes, dependency snapshot omission, pending journal ordering, rollback
command location, retention count, logging and exception identity are unchanged.
Private backup helper test targets now use the owning module. No new external
requirements, filesystem permissions, package or lockfile changes. No added
coverage exclusions. The source watcher and isolated shell fixture include the
new module. When combining application and independent deployment coverage,
subtract all three overlapping deployment package modules.

## Verification

New test rejects invalid managed paths in every one of the four snapshot maps
before starting rollback, leaving manifest, destination and pending state intact;
a restored valid snapshot is still usable. A second test guards observed removal
of the new required module. Independent deployment: 20 tests, 504 statements,
174 branches, 100% coverage. Source monitoring: 39 tests. Bytecode isolation:
5 tests. Full local application: 549 discovered, 545 passed, 4 optional skips,
4068 statements and 1114 branches, 100% coverage (Python 3.13.5). The real
source_monitor package files were retrieved from GitHub tag v1.0.0, verified
against Git blob SHAs 3f2709003431a4ae561ff7b943c8732ffd755559 and
ea044afc03c9c22213b386ca4c3d50e7ac96d843, and used via a separate PYTHONPATH.
This is source-level verification, not verification of the locked release wheel.
No dependency source is bundled or vendored. The pinned wheel remains unchanged.
The verifier requires full regression, independent deployment coverage,
Ruff/Radon, AST comparison, five paired no-op timing rounds, cross-version
backup metadata/content equivalence and rollback, and offline deployment
integration. Timing is advisory; rollback comparison checks bytes and modes,
not mtimes (the backup format does not preserve original mtimes).
Local complete offline shell integration passed (exit 0), including SIGKILL,
rollback, reapply and automatic startup. Three paired no-op rounds passed:
dry run 924.699 -> 898.709 ms (-2.81%); apply 876.044 -> 851.185 ms (-2.84%).
Both cross-version rollbacks restored original file bytes and modes and the
original manifest; backup metadata and blob inventories matched, with no
pending journal or staging left. Ruff/Radon and five-round comparisons still
require clevo verification.
No whole-tree atomicity, new race protection or power-loss durability is claimed.
