# Phase 16j.7a — picture-frame release preparation

Release candidate `v1.0.3`. Previous published tag: `v1.0.2`.

## Changes since the previous release

- Use the released, checksum-pinned Source Monitor v1.0.0; keep Pushover v1.1.0 optional.
- Include only recognized editable shared dependency checkouts, never the entire installed package directory.
- Monitor selected Python, active frame INI and web sources independently of animation.
- Coordinate settling across application, deployed web and editable dependency roots.
- Validate changed files before restart; retain the pending batch on validation or scan failure.
- Abort process replacement when worker joins or web-server termination fail; preserve manual restart and add `--no-auto-restart`.
- Add isolated real process replacement tests and focused monitoring regressions.

## Recorded verification

Phase 16j.6a, Python 3.14.4: 411 Python tests passed, 3,394 executable statements and 948 branches, with 100% coverage. All 21 JavaScript tests passed with 100% line, branch and function coverage. The isolated Pushover fixture was supplied, so no tests were skipped. Combined Bandit, current-source and historical Gitleaks scans, dependency checks and published shared-package checksum verification passed in Phase 16j.6b; reviewed suppressions and historical fingerprint exclusions remain in effect. The two locally developed distributions are not indexed by PyPI and were not covered by its vulnerability database. Desktop restart testing was reported functioning properly in Phase 16j.6c; physical GPIO/Raspberry Pi behavior was not independently verified. The release candidate still requires final staged review and hosted CI before tagging.
