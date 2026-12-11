# Phase 38j — Candidate publication manifest

`PUBLIC-FILES-38j.txt` lists explicit candidate paths from the reconstructed Phase 38i.3 tree. It is not a clearance to publish. Historical phase documentation, personal launcher, real INIs and backups, databases, local archives, caches, old root benchmark scripts and the editable favicon XCF are excluded. Keep the manifest and this report local for now.

Before staging, verify the intended license (the reconstructed LICENSE is GPLv3, while webserver/package.json declares ISC), review third-party rights and binary asset metadata, and inspect the actual local files for secrets. Required sunrise/sunset GIFs are not bundled. Review webserver/README.md as well. No Git index from the user's machine is available.

After review, from the repository root, preview with `git --literal-pathspecs add --dry-run --pathspec-from-file=documentation/PUBLIC-FILES-38j.txt`. Do not use force or add entire directories. Only after approval, repeat without `--dry-run`, inspect `git diff --cached --name-status` and `git diff --cached`, and check `git ls-files` for unexpected tracked paths. Do not push until clean checkout validation and licensing review are complete.

No production code changed. No regression suite run for this documentation-only phase. Candidate paths were checked for existence in the reconstructed tree; local differences and hosted CI remain unverified.
