# Phase 32d — Conditional simplification

- `display_utils`: return directly from formatting branches; remove redundant else after return.
- `image_processing`: return early for images that do not need resizing; preserve opaque RGBA optimization and temporary image ownership.
- `optional_hardware`: return early when no sensor factory is available; retain exception logging and fallback.

Baseline and updated runs: `python -m coverage run -m unittest discover -s tests` and `python -m coverage report`.
Both: 326 tests passed, 2944 statements and 790 branches, zero missing statements or partial branches (100%). Existing tests cover all changed branches. No webserver changes; webserver and physical hardware not retested.
