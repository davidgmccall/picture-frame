# Phase 17e.1 — Image loading and brightness investigation

## Baseline and decision

Picture-frame v1.0.3 plus the accepted Phase 17b–d increments. The target
machine passed 416 Python tests, 21 JavaScript tests and 100% coverage.
Production files are unchanged in this increment. Preserve the existing RGB
brightness lookup table and neutral-brightness shortcut. Investigate the
non-neutral RGBA path before adopting a new optimization.

`load_picture` decodes a source, adjusts brightness, then converts to RGBA.
For RGBA inputs at non-neutral brightness, native Pillow creates a black
image with the original alpha, blends, and the application copies the already
RGBA result. The candidate maps each RGB component with the existing bounded
lookup table, leaves alpha unchanged, and returns the owned result. Candidate
uses the native path outside the tested factor interval [0, 2]. Metadata is
cleared for the non-neutral LUT path to match the measured native blend output.

## Benchmark

`python3 -m benchmarks.benchmark_image_loading --rounds 7 --repeats 2`

The benchmark uses deterministic tiled random fixtures in a temporary directory,
not personal photos. JPEG and PNG decode are measured separately from an
already-decoded adjustment stage. Each method/trial uses a fresh subprocess,
three warmups and the requested timed cycles, including explicit result close.
The current full load calls production code. The current adjustment-only stage
mirrors its successful path. The reuse candidate returns an owned RGBA result
without the redundant conversion; rgba-lut additionally uses an alpha-identity
lookup table. Candidate functions intentionally propagate failures; they do not
implement production's callback fallback contract. They must not be installed
as application code. Preflight compares exact pixels, mode, size, metadata,
and original source contents for RGB, RGBA, L, LA and eight factors (including
negative and >2 fallback cases). Timed trial output hashes and metadata must
match and sampled FD/thread counts cannot grow. Peak RSS includes the process
and input allocations; pre-HWM is reported. RSS growth is measured after warmup.

## Independent measurements

Linux x86_64, Python 3.13.5, Pillow 12.3.0, 3000x2000 synthetic fixtures.
The initial run (four measured cycles, one trial) completed nine case/stage
comparisons before the execution limit; grayscale adjustment was completed
separately with three cycles. A second RGBA-dim comparison used three measured
cycles and two fresh processes per method. The latter results:

| Stage | Current ms | Reuse ms | RGBA LUT ms | Current peak MiB | LUT peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full load | 65.435 | 66.669 | 55.830 | 163.79 | 140.89 |
| Adjustment | 28.304 | 25.661 | 9.325 | 165.96 | 143.01 |

Initial RGBA results: full load 65.347 -> 56.108 ms; adjustment 26.206 ->
9.544 ms. Candidate reduced end-to-end time by approximately 15% in both
runs, and isolated adjustment time by approximately 64–67%. Peak reduction
was approximately 23 MiB. No sampled FD/thread growth or post-warmup retained
RSS growth was reported in these trials. Neutral RGBA, RGB JPEG and grayscale
are not modified by the RGBA LUT; differences in their timings are noise or
cleanup-path differences, not evidence of a new brightness optimization.

No production changes were made; no full regression suite was rerun. Local
Pillow differs from the target's 12.1.1, fixtures are synthetic, and these
short trials do not establish real-photo or Raspberry Pi performance. Run the
benchmark on the target before selecting the candidate. If accepted, add
production fallback, exception cleanup, metadata and ownership regression
coverage before repeating full application tests and memory measurements.
