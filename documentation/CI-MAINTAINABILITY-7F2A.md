# CI Phase 7f.2a — Legacy home-repeat scheduling policy

## Scope and discovery

`Display.isHomeToday()` has no production call site in the 199-file audited candidate. The visible Repeats menu changes its instance settings, but the active selection worker computes a fixed three-hour cutoff. No holiday-specific branch exists in the legacy method. Do not enable the policy, change the cutoff, or remove the settings/menu as part of a behavior-preserving extraction. Review whether these controls should be restored to active use or removed in a separate, explicitly approved change.

Move only the weekday/weekend repeat-window calculation into the existing `pictureframe/photo_selection.py` module. Keep the public display method, anniversary precedence, optional local clock resolution, and truthy home override in place. Preserve the original boundary comparisons, including unusual reversed and overlapping values. No new module, dependency, initialization, mutable state, configuration option, source-watch scope, or coverage configuration is introduced. The wrapper passes both existing schedule attributes; it assumes normally initialized Display instances. No new active runtime behavior is intended.

## Verification

All 199 baseline candidate files verified against Phase 7f.1. Exactly three candidate files change; this phase note is outside that inventory. Static architecture counts remain 199 candidate files, 98 Python files, 34 production/CI Python files, 44 internal edges and no detected multi-module static cycles. Main module changes from 2,082 to 2,079 lines. This deliberately small extraction is not an attempt to maximize the maintainability index.

Two new display tests exercise five alternative schedule ranges (840 day/hour cases), clock selection, override identity and anniversary precedence. All 16 display-method tests pass with both original and extracted implementations. Local source-watch (32), worker (33), and collage-selection (13) suites pass. Full local Python 3.13.5 regression: 515 discovered, 511 passed, four optional Pushover skips, 20.377 seconds; 3,698 statements and 1,020 branches, no misses, 100% coverage using the local include-based equivalent application coverage configuration. Both production modules remain included in the repository's existing coverage configuration. Local Ruff/Radon unavailable; installer runs actual scanner and coverage gates on clevo. No physical-device or performance measurements in this increment; the extracted policy is not called by the production selection loop.

## Installation

Use the consolidated external bundle and its `install-and-verify.bash`. It compares the complete source inventory and deterministic architecture report before and after installation, rejects mixed or unexpected source states, and runs targeted and full regressions. Phase documentation stays in this directory. No private files are included.
