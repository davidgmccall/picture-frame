# Phase 17e.2a — Animation performance investigation

Baseline: Picture-frame v1.0.3 (`f8ec7f3058b63a36de3dce8d1441a81e1d80e958`),
with accepted Phase 17e.1b image processing. This increment adds only a benchmark
and this report. No runtime source, tests, configuration or dependency changes.

## Findings

Eight slide transitions already reuse one Tk photo. Nine grow transitions
repeatedly resize the display-sized source using Pillow's RGBA bilinear path.
There is no blend operation in this transition module. The benchmark drives the
actual transition state machine and compares the current `_photo` implementation
with an opacity check and RGB conversion at each resized frame, or a single RGB
preparation per opaque grow sequence. The latter includes preparation and cleanup
costs. Mixed-alpha images use native RGBA resizing after the opacity check.
Native-size and absent-size requests continue to use the original source.

The candidate's prepared RGB is explicitly closed after each sequence. It is
never cached globally. Production integration would require explicit lifetime
and invalidation rules for interruption, source mutation/replacement, canvas
resize, collage changes and exceptions. It retains one additional display-sized
RGB image during growth; measure peak RSS before accepting the implementation.
Pillow RGB internal storage can use four bytes per pixel (about 5.93 MiB for
1440x1080), so do not assume that the optimization saves memory.

## Verification and results

Python 3.13.5, Pillow 12.3.0, x86-64. Three rounds, 12 configured steps,
1440x1080 source, 1920x1080 canvas. All pixel and geometry preflight checks
passed: all 17 transition kinds on small opaque and mixed-alpha images, plus
full-size slide/grow comparisons. All 16 existing image-transition tests passed.
Real Tk timing was measured under Xvfb, not physical display hardware. Pixel
hashes are captured at the Pillow-to-Tk boundary using the simulated canvas,
not by reading actual screen pixels. No scheduled inter-frame delays included.

| Workload | Native ms | Per-frame ms | Prepared ms |
|---|---:|---:|---:|
| Simulated opaque grow | 273.562 | 193.718 | 143.531 |
| Simulated mixed grow | 310.303 | 270.630 | 311.732 |
| Real Tk opaque grow | 333.524 | 267.424 | 219.429 |
| Real Tk mixed grow | 527.938 | 560.312 | 529.247 |
| Real Tk opaque slide | 25.710 | 27.253 | 26.250 |
| Real Tk mixed slide | 279.459 | 284.920 | 283.585 |

Opaque grow: 13 ticks across each method. Median slowest tick with simulated
canvas: 36.244 ms native, 22.449 ms prepared. Real Tk: 45.625 ms native,
35.391 ms prepared. Mixed timing variation is not evidence of a speedup.
The preparation cost is included in the first tick. Canvas construction and
teardown are excluded from measured transition duration. Timings include
mock dispatch overhead and do not measure entire application polling.

## Next steps

Run on the user's machines, with an existing X display or Xvfb. Compare opaque
and mixed-alpha workloads. Retain the current slide path and transition geometry.
The existing grow state machine can overshoot the final size before completion;
this benchmark deliberately preserves that behavior, not a proposed geometry fix.
No full regression rerun was performed for this benchmark-only increment.
The outstanding Phase 17e.1c combined regression and coverage remains required.
