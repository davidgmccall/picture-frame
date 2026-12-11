# Phase 33g — Final regression and benchmark report

Reconstructed Phase 31h-full plus Phase 32a–f and Phase 33a–f (including 33d.1 and 33e.1). No production changes.

## Python regression
337 tests passed in 4.528 seconds. Coverage: 2,969 statements, 800 branches, zero missing statements or partial branches (100%). Previous reported Phase 32f baseline: 327 tests, 2,944 statements, 790 branches.

## JavaScript regression
18 of 19 tests passed. Navigation integration failed to start because Express is not installed. Run `npm ci` and `npm test` locally (or `node --test tests/*.test.js`).

## Headless benchmarks
- Anniversary query: 3.895 ms without indexes, 0.138 ms with indexes.
- Regular selection: 72.613 ms without indexes, 59.015 ms with indexes.
- Timestamp conversion: reference 81.374 ms, optimized 22.088 ms (3.68x).
- RGB brightness: reference 61.976 ms, optimized 54.662 ms (1.13x).
- Resize 4000x3000 to 1920x1440: 150.312 ms median.
- Stability: 50 cycles completed with no sampled RSS, FD or thread growth. A separate 1,000-cycle run timed out after the 750-cycle sample; RSS 105.37 to 105.43 MiB, FDs 4, threads 10 unchanged through that sample.

These are synthetic headless workloads, not paired whole-application comparisons against Phase 32f. Live GUI, physical hardware, multi-day stability and HTTP integration remain unverified. Command acknowledgment remains deferred because the user reported navigation working reliably.
