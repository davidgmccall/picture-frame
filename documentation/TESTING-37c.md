# Phase 37c — Transition pixel verification

Added a headless regression test in `tests/test_image_transitions.py` using a patterned RGBA image and actual Pillow bilinear resizing. The Tk PhotoImage boundary captures pixels before temporary images are closed. Tests compare downscaled, upscaled and native-size output against Pillow, verify temporary ownership and confirm the source remains unchanged.

No production changes. Existing image processing tests already cover brightness, thumbnails, transparency and resizing.

Validation: `python -m coverage run -m unittest discover -s tests` — 351 tests passed in 4.710 seconds. `python -m coverage report` — 3066 statements, 830 branches, zero misses or partial branches. Live Tk rendering, HTTP integration, rotation-specific additions and benchmarks were not tested in this phase.
