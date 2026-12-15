# DETECT-6 — Detection release preparation

Release candidate: **2.11.0** (minor feature release; existing v2.10.0 tag preserved). Not yet tagged or published. See [DETECT-6b](DETECT-6b.md) for the completed local qualification and remaining publication gates. The observations below are historical preparation evidence.

## Changes and scope

- Bounded OCR and face backfill, content/recipe/orientation-bound portable cache results, immutable acknowledged baseline, resumable producer and delivery checkpoints.
- Scheduled fleet production, consumption and desktop recovery, retry-only targeted recovery between full inventories, durable incident suppression, read-only operational checks.
- History-preserving scanner behavior, verified relocation receipts, conservative missing-file audit and cleanup, bounded retention of verified completed backups.
- Targeted model, OCR, file, catalog and checkpoint reconciliation with verified backups and no destructive bulk rewriting.

The fleet-specific runtime, scheduling and recovery increments are deployed outside the public checkout. The public source and public documentation do not include personal host configuration, receipts, data or the full private bootstrap. Keep the deployment archive set and verification state separately. [Detection operations](DETECTION-OPERATIONS.md) describes the distinction.

## Recorded production evidence (2026-12-14)

- 143 focused operational/reconciliation tests passed; this is **not** the full repository test count or a coverage claim.
- Four catalogs passed integrity checks and foreign-key checks; 185,444 catalog records accessible, no missing entries at the snapshot.
- 91,986 visible records with current dimensions/text/face stamps; remaining stale entries were generated preview images deliberately excluded from the residual review. Counts aggregate per-host records, not unique photographs or fresh inference.
- All four hosts reported cron-correlated successful cycles. One manually initiated final producer verification found 22,967 cached pairs, zero deferred work and zero inference attempts; publication advanced normally and left no unpublished local batches.
- One new batch was published and acknowledged locally by the producer; all peers passed compatibility preflight. Peer batch acknowledgments were not yet demonstrated at the snapshot.
- A local corrupt image was restored from a verified remote original and its detection caches repaired. Three obsolete historical catalog rows were retired after verified backups and explicit cross-host review, without replacing the valid destination or modifying sync history.

These are dated observations, not permanent guarantees. Full content integrity, storage health, real notification delivery, organizer exit status, and a later unattended producer cycle after reconciliation were not established by this snapshot. The complete repository regression suite, coverage gates, dependency checks, exact staged review and hosted CI remain release gates. No blanket 100% coverage claim is made for the new operational scripts.

## Release sequence

1. Install these documentation/example updates without changing live INIs or staging files.
2. Run the current full repository Python and JavaScript CI verification on an isolated copy of the candidate source; retain logs and a file-hash manifest. Separately run the focused operational suite and read-only fleet verification, including named delivery receipts.
3. Inspect new/modified files and test/coverage results; resolve failures and rerun. Confirm that the live source still matches the tested manifest. Review privacy, dependencies and security checks. Do not add logs, databases, real INIs or runtime state to Git.
4. Set the approved version, update README and changelog release markers to match, rerun applicable gates, stage only reviewed paths, commit and push to both remotes. Confirm hosted CI against the exact commit SHA before tagging/publishing. Never force-push or assume earlier green CI applies to a new commit.
5. Confirm matching tag targets and release artifacts on both hosts. Record final verified counts and any remaining operational follow-ups separately.
