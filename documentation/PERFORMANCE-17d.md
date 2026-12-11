# Phase 17d — Isolated RGBA memory and resource comparison

Baseline: Picture-frame v1.0.3 (`f8ec7f3058b63a36de3dce8d1441a81e1d80e958`)
plus Phase 17b–c. No production or regression-test source changes are included.

## Measurement

Run `python3 -m benchmarks.benchmark_rgba_memory --iterations 12 --repeats 2`
on Linux, with the application stopped for less CPU and memory contention.
Each method and scenario runs in a fresh subprocess. Source fixtures are
synthetic, generated in small tiles to avoid a large initialization allocation.
The parent rotates method order across repeats. Linux `/proc/self/status`
VmHWM records the kernel-reported process RSS high-water mark, including native
Pillow memory. Baseline RSS and pre-resize HWM are recorded separately, since
HWM is cumulative over the child lifetime. The first resize is the cold cycle;
two further warm-up cycles precede the measured cycles. Current RSS, descriptor
and thread counts are sampled after each measured result is explicitly closed.
The net and maximum retained growth are relative to the post-warm-up sample.

The benchmark verifies source hashes before and after the trial and compares
output hashes across all three implementations. Output hashing takes place after
the measured HWM so it does not inflate that measurement. `--extract-pixels`
includes full output byte extraction in the timed workload. RSS is not a
Python-only allocation metric, a per-operation allocation total or an exact
measure of all transient allocations. It includes interpreter, source image,
allocator retention and other process memory; Linux RSS accounting is approximate.
No universal memory-growth threshold is asserted. Descriptor/thread checks
are sampled, not continuous. Small RSS differences require repeat trials.

## Independent local results

Python 3.13.5, Pillow 12.3.0, Linux x86_64, five measured cycles and one trial
per method/scenario, resize and close without full output byte extraction:

| Scenario | Native HWM (MiB) | v1.0.3 HWM (MiB) | Candidate HWM (MiB) |
| --- | ---: | ---: | ---: |
| Solid downscale | 221.65 | 219.75 | 219.74 |
| Varied downscale | 221.77 | 219.98 | 219.86 |
| Strong downscale | 196.65 | 198.81 | 195.88 |
| Single nonopaque pixel | 221.78 | 219.91 | 219.93 |
| Mixed-alpha upscale | 121.80 | 121.66 | 121.75 |
| Opaque upscale | 121.90 | 121.91 | 121.91 |

All 18 trials passed hash and sampled resource checks; maximum post-warm-up
retained RSS growth was +0.00 MiB rounded in each trial. A separate 100-cycle
opaque-upscale trial per method included output byte extraction:

| Method | HWM (MiB) | Max retained growth (MiB) | Median ms/cycle |
| --- | ---: | ---: | ---: |
| Native | 132.41 | +0.01 | 37.859 |
| v1.0.3 | 132.42 | +0.02 | 35.716 |
| Candidate | 132.43 | +0.01 | 32.616 |

All three sustained trials passed the hash and sampled resource checks. There
is no material peak-memory regression evident in these local trials. The
previous full application stability benchmark also passed, but was not rerun
for this benchmark-only increment. Full deployment-machine timing and memory
results, prior Phase 17b–c regression results and real GUI/hardware behavior
remain acceptance gates. The synthetic tiled fixtures differ from Phase 17a's
full random-color fixtures, so timings should only be compared within a run.
