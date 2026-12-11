# Phase 17e.2d.2 — Final animation benchmark instrumentation

## Scope

Benchmark-only correction. Production `pictureframe/image_processing.py` and
`pictureframe/image_transitions.py` remain identical to the accepted versions.

- `benchmark_animation_memory.check_closed` clears the caught exception's
  traceback. The check still rejects a usable/open image. This avoids retaining
  the closed image through Pillow's stored exception and the probe's frame.
- `benchmark_animation_growth` retains the former faulty probe as `legacy_probe`
  for the explicit legacy experimental control. Cleared mode now uses the same
  corrected function as the ordinary memory benchmark. The reference-cycle demo
  additionally requires immediate release for the corrected probe.
- Exact median timing and ordered per-cycle tick checks are preserved. Packed
  duration, tick and resource-sample arrays are allocated before baseline RSS;
  action counts are aggregated. Result conversion and median sorting occur after
  the final RSS/HWM measurements. Storage is proportional to the requested
  iteration/sample count, but it is reserved up front rather than growing each
  cycle. The output schema is unchanged. The parent also checks action counts.
- Source hashes, explicit close checks, per-cycle Tk image cleanup, sampled FD
  and thread checks, and optional allocator diagnostic remain unchanged.

## Verified on clevo before this increment

Phase 17e.2d.1a, Python 3.14.4 / Pillow 12.1.1: the 5,000-cycle cleared
workload released 5,000/5,000 prepared images before cyclic GC, with +0.129 MiB
RSS growth matching the native control. The legacy probe reached 2,186 live
closed images and +5.715 MiB RSS before final GC. The full-size Tk churn workload
had 93.867/110.582 MiB native/current reported peak RSS, but both had +0.137 MiB
sustained RSS growth. Peak memory is a separate measured tradeoff.

## Local verification of this increment

Python 3.13.5, Pillow 12.3.0, psutil 7.2.2, Linux x86-64. Exact accepted source
hashes verified. All 22 transition regression tests passed. Syntax and whitespace
checks passed. Closed-image probe accepted None and closed images, rejected an
open image, and released a closed image immediately via weak reference.
The legacy demo still reproduced retention until GC. Small smoke runs checked
sample intervals of 1, 2 with a nonmultiple final cycle, and greater than the
iteration count.

200 measured cycles per implementation, 16 warmup, source 320x240, canvas
400x240, 12 steps:

| Case | Native RSS growth MiB | Current RSS growth MiB | Native/current median ms | Speedup |
| --- | ---: | ---: | ---: | ---: |
| Simulated opaque | 0.00 | 0.00 | 11.896/7.419 | 1.60x |
| Simulated mixed | 0.00 | 0.00 | 14.036/13.897 | 1.01x |
| Simulated churn | 0.01 | 0.00 | 11.852/7.870 | 1.51x |
| Tk opaque | 0.22 | 0.22 | 25.101/18.237 | 1.38x |
| Tk mixed | 0.22 | 0.22 | 31.186/30.532 | 1.02x |
| Tk churn | 0.36 | 0.30 | 26.309/20.030 | 1.31x |

The grouped Tk run timed out at the execution limit after the opaque/mixed
comparisons and native churn worker; churn was rerun as a complete independent
pair and passed. No FD/thread growth in the completed workers. Real Tk uses
Xvfb, not a physical Raspberry Pi screen. 1,000-cycle native/legacy/cleared
allocator runs all passed. In the 5,000-cycle cleared run, RSS growth was
+0.012 MiB and created/closed/released/live was 5000/5000/5000/0; no objects
collected during final GC. The full application and JS suites were not rerun
for this benchmark-only change.

## Acceptance on target

Repeat the original 640x480 / 800x480 simulated and Tk 200-cycle comparisons
and the full-size peak comparison. Repeat the probe demo and a cleared
5,000-cycle run. The earlier baseline reports are historical measurements with
known instrumentation bias; compare with the corrected runs rather than
rewriting them. RSS/HWM are observations, not proof of indefinite stability.
No forced GC or allocator trimming is added to production. If the target
results confirm the expected behavior, close the animation investigation and
proceed with thumbnail/MMS benchmarking.
