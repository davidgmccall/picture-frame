# CI Phase 6e — Static-analysis closure

Verification: clevo, December 5, 2026, `chatgpt(20261205-203543).log`.

## Candidate and environment

The runner verified the original Phase 4 manifest and 198 original findings, and independently verified all 199 current candidate paths against the exact Phase 6a–6d reconstruction: 25 changed contents, 174 unchanged. Both candidate snapshots and working-tree contents remained unchanged during the scan. No analysis packages were installed or upgraded. The recorded versions were Python 3.13.18, Ruff 0.17.6, Bandit 1.9.4, Vulture 2.16, Radon 6.0.1, ShellCheck 0.11.0, Actionlint 1.7.12 and Node 22.22.1. Scope: 98 Python files (34 production/CI), 12 JavaScript files, six shell scripts and one GitHub workflow.

## Results

| Analysis | Original | Final | Removed |
|---|---:|---:|---:|
| Ruff | 45 | 5 | 40 |
| Bandit | 91 | 91 | 0 |
| Vulture | 27 | 23 | 4 |
| ShellCheck | 2 | 0 | 2 |
| Actionlint | 0 | 0 | 0 |
| Syntax | 0 | 0 | 0 |
| Radon complexity | 30 | 30 | 0 |
| Radon maintainability | 3 | 3 | 0 |
| Total | 198 | 152 | 46 |

All 152 current findings matched original locations after line mapping. Forty-six original findings are absent; zero current findings are unmatched. The strict scan gate passed: precisely five retained E402 warnings in `picture-frame.py` (54, 55, 63, 64, 136), zero other selected Ruff findings, zero ShellCheck, Actionlint or syntax findings. Both verification and tee exited zero. `git diff --check` passed; status reports 49 modified tracked and 26 untracked paths. No new warning suppressions were introduced in the corrective increments.

## Disposition

- Bandit: 80 low, 11 medium, zero high severity. Phase 6a reviewed all 91; no confirmed vulnerabilities among those findings. All current locations match the prior findings, including seven B608 SQL construction locations in `picturesDB5.py`. Parameter binding is protected by the additional combined-filter regression. Existing trusted-local-environment assumptions remain in force. See `CI-STATIC-SECURITY-6A.md`.
- Ruff: the 40 removed findings comprise all targeted correctness and redundant-code issues plus eight import-placement warnings. Five intentionally ordered startup imports remain. See `CI-STATIC-CORRECTNESS-6B.md` and `CI-STATIC-CLEANUP-6C.md`.
- Vulture: 14 attributes, two methods and seven variables remain, classified in Phase 6c as required framework interfaces, dynamic accesses or test fixtures. All 23 match the original findings. Four unnecessary variables were removed. No automatic deletions or new whitelist entries.
- ShellCheck: both original findings are absent. See `CI-STATIC-SHELL-6D.md`.
- Radon: 26 grade-C and four grade-D blocks; no grade E or F. The four grade-D locations are `picture-frame.py:1455` (24), `pictureframe/image_transitions.py:65` (23), `picturesDB5.py:906` (22), `pictureframe/source_watch.py:173` (21). Maintainability index flags `picture-frame.py` (0.00), `picturesDB5.py` (4.07), `deploy-webserver.py` (9.07). These are advisory targets for Phase 7, not demonstrated defects. Prefer genuine readability and responsibility improvements over metric-only rearrangement.

## Evidence boundaries and next gate

The Phase 6d clevo regression reported 483 application tests (479 passed, four optional Pushover skips), 100% application statement/branch coverage, 15 deployment-helper tests and 100% helper coverage, plus successful deployment integration and 14 CI utility tests. Phase 6e did not repeat execution tests. Location matching is not proof of semantic equivalence or absence of vulnerabilities. Version inventory checks do not attest every installed tool binary. The Phase 6e manifest is not a new locked-regression or credential-audit certification; repeat both for the final publication candidate after Phase 7. Retain private scanner reports and manifests locally, not in the public repository. No commit, push, tag or hosted CI run was performed by Phase 6e.
