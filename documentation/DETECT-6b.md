# DETECT-6b — Release candidate 2.11.0

## Qualified baseline (2026-12-15)

The local release qualification completed all sixteen gates. The Python 3.13.18
locked CI environment ran 1,647 application tests without skips, covering all
11,006 statements and 3,536 branches across 78 measured files. Python 3.14.4
also achieved exact 100% coverage (10,990 statements and 3,536 branches).
Thirty CI tooling tests and twenty deployment tests passed with 100% coverage;
27 JavaScript tests passed with 100% line, branch and function coverage.
The locked Python and npm audits found no known vulnerabilities within their
scope. Source Monitor 1.0.0 is a separately verified hash-pinned upstream wheel,
not covered by the PyPI audit; the Pushover 1.1.0 integration uses verified upstream
source and offline tests, not a live notification.

Four catalogs passed integrity and foreign-key checks, with 185,444 accessible
catalog entries, zero missing entries and all four named batch acknowledgments.
Counts are per-host records, not unique photographs. Only generated preview
metadata remained stale in the final inventory. The producer checkpoint had
no unpublished work. Scheduled recovery and consumer/producer logs correlated
with cron invocations. These are point-in-time observations, not proof of every
photo's bytes, disk health, live notification delivery or organizer exit status.

A targeted orientation-sensitive repair preserved manual rotation/mirror settings,
photo bytes, sync history and checkpoints. Automatic EXIF orientation (`NULL`)
and an explicit unmirrored override (`0`) are distinct. Derived detection results
must match the actual orientation. The repair and fleet bootstrap are private
operational increments, not part of the public installation. No fleet-specific
credentials, reports, photos or recovery state belong in Git.

## Release version correction

The original candidate number 2.10.0 was already used by an annotated tag
on both repository hosts. That tag references a historical CI commit whose
VERSION is 2.9.0. Preserve the tag unchanged. Use 2.11.0 for this candidate;
no production code or test changes are needed for the renumbering.

## Publication checklist

The version and documentation are prepared locally. A private configuration backup
is excluded from the candidate and a relocation test uses a fictional timestamp.
Existing fleet-specific migration conventions require human review before staging. The candidate is not a
published release. Verify the exact candidate, inspect all tracked and untracked
changes and review privacy/security findings before staging. Commit only the
reviewed tree; verify GitHub and GitLab CI for that exact commit before tagging.
The README latest-release label and changelog publication status must reflect
actual publication. No force-push or rewrite of existing tags is required.
