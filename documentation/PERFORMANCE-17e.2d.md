# Phase 17e.2d — Animation memory and sustained stability

## Scope

Benchmark-only increment following the accepted Phase 17e.2b–c production
implementation. No application or regression-test files are changed.

Run `python3 -m benchmarks.benchmark_animation_memory --help`. Requires Linux,
Pillow and psutil; `--tk` additionally requires Tk and a display (Xvfb is fine).
The benchmark reuses the frozen native transition loop, source generator and
canvas simulation in `benchmarks/benchmark_animation.py`, and calls the actual
current `pictureframe.image_transitions.transition` for the optimized method.

## Method

Each method/case/trial gets a fresh subprocess, with trial order reversed on
alternating repetitions. The Linux `/proc/self/status` VmHWM includes transient
allocations that between-cycle RSS sampling can miss; it also includes import,
source creation and warmup allocations, so cold and warm high-water marks are
reported separately. Process RSS and sampled FD/thread counts are collected
using psutil. The X server's memory is not included. RSS is not a measure of
live Pillow allocations: an allocator can retain freed pages. No artificial
RSS threshold is asserted. Compare steady-state samples at multiples of eight
cycles for the churn case, because actions and source opacity repeat every eight.

The workload uses one long-lived canvas and one or two deterministic sources
per process, all nine grow anchors, complete transitions, and (churn only)
cancellation, source replacement, and canvas resize while a transition is
active. Both opacities are exercised for all four churn actions. Warmup must
include at least eight cycles. The workload verifies closed prepared copies on
invalidation and completion, absence of cached state after cleanup, original
source digests, equal tick counts across methods, and stable sampled file
and thread counts. With Tk, image names must return to their initial set after
each cycle. Cancellation invokes the real clear_prepared helper and simulates
canvas cleanup; the previous phase's regression tests exercise the actual
Display lifecycle integration. No mock call histories retain Pillow/Tk objects.
Timing measures transition work and cleanup, not scheduled display delays.
The existing Phase 17e.2b–c benchmark separately checks exact frame pixels and
geometry; this stress benchmark checks source integrity, cleanup and tick counts.

## Local validation

Reconstructed accepted source from the previous incremental archives and
patches. Python 3.13.5, Pillow 12.3.0, x86-64. All 22 existing animation tests
passed. All smoke and stress checks passed, including actual Tk under Xvfb.

| Workload | Native VmHWM MiB | Current VmHWM MiB | Current net RSS MiB |
|---|---:|---:|---:|
| 1440x1080 opaque, simulated, 4 measured / 8 warmup | 131.72 | 131.82 | 0.00 |
| 1440x1080 opaque, Tk, 4 measured / 8 warmup | 150.58 | 157.45 | 0.00 |
| 1440x1080 churn, simulated, 32 measured / 8 warmup | 137.67 | 137.70 | +0.03 |

Full-size Tk opaque median cycle: 338.178 ms native, 242.708 ms current (1.39x).
The 32-cycle full-size churn test had eight of each action and 332 rendering
steps per method; sampled FD/thread counts remained constant. Small 160x120
workloads also passed 100 measured cycles per method/case in simulated mode and
24 per method/case in real Tk mode; maximum current net RSS change was +0.17
MiB in simulated mode and +0.04 MiB in Tk mode. Small workloads ran concurrently
for smoke/stability testing, so their timings should not be used to compare
performance. The short full-size runs are preliminary; the additional Tk HWM
of about 6.9 MiB is consistent with a retained opaque RGB copy. No claim of
zero leaks for indefinite playback or Raspberry Pi-specific peak memory is made.

## Hardware verification

Run full-size repeated trials and longer reduced-size stress tests as described
in the installation instructions. Compare native/current HWM, post-warmup RSS
trend, equal tick counts, resource counts, and completion of all lifecycle
checks. Preserve the accepted production optimization unless reproducible memory
or correctness regressions justify another change. Physical display smoothness
and Holiday Display combined regression remain separate verification tasks.
