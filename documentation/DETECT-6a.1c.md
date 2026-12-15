# DETECT-6a.1c — Maintenance coverage

Add 22 focused tests for automatic missing-file cleanup and backup retention.
Exercise invalid observation state, incomplete inventory, storage identity and
file races, changed catalog fingerprints, remote shrink, incomplete or
inconsistent backup receipts, retention budgets, changed workspaces, nested
log directories, and command entry points. All operations use disposable
fixtures; no real photographs or catalogs are accessed.

Separate 38 single-line conditional return/raise/continue guards into explicit
blocks (16 cleanup, 22 retention). The installer checks exact original or
updated checksums and AST equivalence before testing and installing. Existing
retention ages, budgets, locks, deletion safeguards and CLI behavior remain
unchanged. Private deployed runtime copies are not replaced.

Targeted gate: 62 tests, 386 statements, 154 branches, zero missing. Full
repository coverage and Python 3.13 CI environment qualification remain
separate release gates. Verification retains source backups and reports in the
private state directory.
