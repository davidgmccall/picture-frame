# Phase 17e.2d.1 — Animation growth diagnostics

No production modifications. This increment adds a diagnostic that imports the
accepted Phase 17e.2d workload. Keep that workload unchanged for the legacy
control. It compares fresh process invocations of native, optimized with the
original close probe, and optimized with a traceback-clearing close probe.

## Finding

Pillow's `Image.close()` replaces its image core with a DeferredError holding
an exception. The benchmark's intentional `getpixel()` call raises that stored
exception; its traceback retains the image through the frames. A small
weak-reference experiment reproduced the cycle on Python 3.13.5/Pillow 12.3.0:
original probe alive until GC, corrected probe immediately released. This is a
Python wrapper retention effect, not proof of native image buffer retention.
Clearing `error.__traceback__` in the diagnostic avoids the cycle while still
checking that the image is unusable. Production does not perform this probe.

## Method

Each CLI invocation is a separate process. Reuse the long-lived canvas and
existing completion/cancel/replace/resize workload. Wrap `_prepared_source`
and `Image.Image.close` only inside the diagnostic to count prepared images;
track weak references to live copies, dropping each entry on destruction.
Require all prepared copies to have been explicitly closed at each cycle
boundary; require no retained prepared wrappers in cleared mode and no live
wrappers after final collection in all modes. Retain aggregate timing and tick
counts, not per-cycle tuples. Verify borrowed source pixel hashes after memory
measurements, canvas cleanup per cycle, and sampled FD/thread counts. Normal
Python GC policy is unchanged. Optional `--trace` captures Python allocation
snapshots; run separately from ordinary RSS comparisons. Optional `--trim`
uses glibc malloc_trim(0) at the end if available, not in the application.
RSS and Linux VmHWM are observational; do not equate them with live objects.
Tracemalloc does not fully account for native Pillow/Tk allocations. Tracking,
printing, snapshots and dictionary capacity can affect observed memory.

## Local results

Python 3.13.5, Pillow 12.3.0, psutil 7.2.2, x86-64. At 128x96, canvas 160x96,
12 steps and 16 warmup cycles: 1000 opaque cycles native +0.016 MiB RSS,
legacy +0.273 MiB (maximum 120 live closed objects), cleared +0.012 MiB (zero).
5000 cycles legacy +0.266 MiB (max 124, 108 awaiting GC at end), cleared
+0.012 MiB (zero throughout). Both had 65000 ticks, 5000 explicit closes and
5000 releases after final GC. Cleared RSS was flat at every 1000-cycle sample.
At 200 cycles with tracemalloc, legacy before/after GC +53.8/+5.2 KiB,
cleared +16.2/+1.2 KiB. Legacy tracking dictionary capacity was the largest
retained allocation (+4056 bytes). The tracing runs are not timing benchmarks.

Actual Tk under Xvfb, 320x240 source and 400x240 canvas, 200 churn cycles:
native RSS +0.293 MiB, legacy +0.336 MiB (max 45 closed wrappers), cleared
+0.297 MiB (zero). Each had 2075 ticks, 50 of each action. Each optimized
run created/closed/released 150 prepared copies (after final GC for legacy).
All passed source, explicit-close, cleanup, FD/thread checks. Mixed-alpha
100-cycle simulated cleared run also passed (no prepared RGB copies).

Full-size Tk churn, 1440x1080 to 1920x1080, 8 warmup + 8 measured cycles:
native final VmHWM 157.789 MiB; legacy 172.664; cleared 172.633. Net RSS growth
+0.012 MiB in each; 83 measured ticks; 2 of each action. Thus correcting the
probe does not eliminate the separate peak-memory tradeoff (about +14.84 MiB
in this run). This includes source replacement and resize, but does not isolate
which allocation accounts for the peak; the additional prepared copy and
Pillow/Tk/allocator behavior remain candidates. Do not claim peak reduction.

## Reproduction

Run `python3 -m benchmarks.benchmark_animation_growth --probe-demo`.
Compare `--mode native`, `--mode legacy`, `--mode cleared` separately with
`--iterations 1000` and `--iterations 5000`; use `--sample-every 1000` for
long runs. Compare `--trace --iterations 200` in separate runs. For real Tk
use `xvfb-run -a -s '-screen 0 1920x1200x24' python3 -m ... --tk` with
`--case churn --size 320 240 --canvas 400 240 --iterations 200` and again
with `--size 1440 1080 --canvas 1920 1080 --iterations 16 --warmup 8`.

The corrected probe and immediate release checks were verified on Python
3.13.5/Pillow 12.3.0 only. User's Python 3.14.4/Pillow 12.1.1 and physical Pi
measurements remain pending. No full regression rerun was performed for this
benchmark-only increment. The previous 432 Python + 21 JS test results remain
applicable to unchanged production files. Do not conclude the entire app is
leak-free or that the earlier RSS trend is fully explained on every runtime.
