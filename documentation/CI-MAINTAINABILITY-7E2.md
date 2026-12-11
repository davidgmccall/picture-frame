# Phase 7e.2 — Display lifecycle and canvas management

Baseline: verified Phase 7e.1 with Pillow fixture correction. No production
configuration or data changes. Three cohesive helper extractions preserve
shutdown authorization, locking, action order and error handling, canvas
geometry, source identity, PhotoImage reuse, stacking, paint counters and label
updates. No changes to transition or resize algorithms. AST-only shutdown
fixtures bind the real extracted cleanup helper; their assertions are unchanged.
Two new canvas tests pass on both implementations (collage failure stops remaining
slots; small canvas still updates information and retains pending deletion).

Estimated Radon complexities: `_stop_display` 17 -> 8; `_releaseDisplayResources`
10; `createCanvasImages` 14 -> 9; `_updateCanvasImage` 6; `paint` 11 -> 7;
`_paintInformation` 5. Actual Radon and Ruff checked on clevo by installer.
No metric exclusions or coverage exclusions added. Main-module E402 exceptions
remain as previously reviewed; installer selects correctness rules E7/E9/F/B.

Local Python 3.13.5: 495 tests, 491 passed, 4 optional Pushover skips;
3637 statements, 1014 branches, 100% coverage, without sandbox site preload.
Independent canvas 10 and lifecycle 18 tests pass. Paired comparison uses actual
selected methods from bundled reference and current source, disposable 640x480
images on 800x600 canvases, 100 paints and three alternating rounds for each
1/4/5-slot case. No real database, user config, or photo library loaded.
Simulated and real Tk (Xvfb) runs match final geometry, resized image hashes,
labels, call counts and PhotoImage allocations (4/7/8 respectively). Real Tk
also verifies stacking and release of all created Tk images. Sampled FD/thread
counts unchanged. Real Tk current maximum net/peak RSS changes (MiB):
1 slot +2.38/+3.77, 4 slots +1.53/+1.53, 5 slots +1.17/+1.17. Not a leak
threshold or proof of long-run memory behavior. Real Tk median baseline/current
ms/paint: 0.5571/0.5129, 0.3670/0.3593, 0.3351/0.3322. Simulated medians:
0.2043/0.2158, 0.1041/0.1009, 0.0933/0.0916. Short measurements are noisy.
Animation pixel/geometry/ownership and churn memory smoke tests pass.
Benchmark scripts and exact reference remain outside repository in bundle.
Physical Pi display/shutdown, full locked regression and final scans pending.
