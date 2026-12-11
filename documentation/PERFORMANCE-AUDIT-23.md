# Phase 23 — Rendering performance audit

Baseline: Phase 22i, 264 tests passed in 2.703 seconds; coverage 99% (2878 statements, 16 missed, 774 branches, 24 partial).

## Measured peak RSS (MiB)

| Case | Base | Peak | Extra |
|---|---:|---:|---:|
| background-old |139.4|231.4|92.0|
| background-new |139.4|139.5|0.1|
| thumbnail-old |139.4|239.3|99.9|
| thumbnail-new |139.4|193.5|54.1|
| resize |139.4|218.0|78.6|
| collage-4 |139.4|344.5|205.1|
| collage-5 |139.4|392.9|253.5|

The synthetic collage benchmark retains full-resolution RGBA originals and resized copies; it does not measure live Tk images or JPEG decoding. A 4000 x 3000 RGBA buffer alone occupies about 45.8 MiB.

## Findings and proposed sequence

- 23a: `currentImages` retains original, resized and Tk photo for each collage slot. Consider compacting completed slots while retaining the latest original for rotation, web export and cancellation. Verify resizing and layout changes before discarding originals. Add a benchmark matching the proposed ownership policy.
- 23b: `load_picture` decodes and converts to RGBA at original resolution. Consider decoder-assisted scaling only where original-resolution export and rotation semantics permit. Benchmark JPEG and non-JPEG separately.
- 23c: `_photo` creates a new resized Pillow image and Tk photo each scaling step. Investigate skipping repeated dimensions and avoiding overshoot, preserving animation timing.
- 23d: `createCanvasImages` reuses canvas IDs but creates new Tk photos even when resized pixels are unchanged. Investigate reuse with explicit invalidation when pixels change.
- 23e: `openImage` adds/resizes before rotating, and `replaceCurrentImage` replaces both references. Investigate rotating before initial resize without changing visible behavior.
- 23f: `save_web_picture` resizes and encodes synchronously; measure before considering worker offload. Preserve export ordering and error handling. Keep bounded background sampling.
- 23g: investigate scanner separately, based on profiling.
- 23h/i: regression coverage and final benchmarks.

No production code changes. Live GUI, physical hardware and actual photo quality were not tested. Priorities are based on source inspection and synthetic RSS, not a live application profile.
