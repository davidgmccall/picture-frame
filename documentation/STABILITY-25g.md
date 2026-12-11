# Phase 25g stability checks

No production code changes. The headless benchmark now samples native thread count alongside RSS and file descriptors, reports peak sampled growth, and fails if FD or thread counts exceed the warmed baseline at any checkpoint. RSS remains informational because allocator retention is normal.

293 tests passed in 3.083 seconds; coverage 99% (2957 statements, 12 missed, 792 branches, 21 partial). HTML generation, compilation and shell syntax checks passed.

Completed 200-cycle run:
    Cycles      RSS MiB      FDs  Threads
         0       117.10        4       10
        50       117.12        4       10
       100       117.12        4       10
       150       117.12        4       10
       200       117.12        4       10
Net RSS change: +0.02 MiB; FD change: +0
Peak sampled RSS growth: +0.02 MiB; peak FD growth: +0; peak thread growth: +0

The 1000-cycle attempt timed out after the 750-cycle checkpoint; it is not a completed run. Its observed samples:

    Cycles      RSS MiB      FDs  Threads
         0       109.42        4       10
       250       109.48        4       10
       500       109.48        4       10
       750       109.48        4       10

Synthetic image/database workload only; no live GUI, application workers, network services or multi-day soak. Checkpoint samples cannot detect transient growth between samples.
