# Phase 17b–c — Alpha-only resize candidate and regression coverage

Baseline: Picture-frame v1.0.3, `f8ec7f3058b63a36de3dce8d1441a81e1d80e958`.
This increment includes the Phase 17a benchmark and notes, so the separate
17a archive is not required. Production adoption remains conditional on
repeatable deployment-machine timings and the subsequent memory review.

## Implementation

Only inspect the extracted alpha channel rather than the extrema of all four
channels. Convert to RGB, resize with BILINEAR and convert back to RGBA only
when every alpha value is 255. All other images use the original native Pillow
resize, and the existing no-resize/too-small borrowed-source paths are unchanged.
Recheck opacity on each resize; do not cache it across image mutation.

Pillow 12.3.0's in-memory Image context-manager exit does not destroy the image
core. Use `contextlib.closing` for the alpha, RGB and resized RGB temporaries,
including on exceptions, and release the alpha before allocating RGB. The
returned image is owned by the caller, and the original remains borrowed.
This corrects the implicit-close assumption in the preliminary Phase 17a notes.
The benchmark now explicitly closes timed results and compares native Pillow,
the released v1.0.3 implementation and the actual updated production function.

## Verification

Five additional regression tests check sparse/mixed transparency and source
ownership, mutation and opacity rechecking, early release of the alpha image,
alpha extrema failure, and intermediate cleanup on conversion failure.
The 27 image-processing tests passed. A reconstructed checkout tested with
Python 3.13.5, Pillow 12.3.0 and the released Source Monitor source passed 412
of 416 discovered tests (four optional offline Pushover tests skipped because
no release fixture was supplied). 3,405 statements and 950 branches covered
(100%). Expected Python 3.14.4 totals based on the user's verified baseline:
416 tests, 3,398 statements and 950 branches, with no skips when the published
Pushover fixture is supplied. JavaScript files were not modified or tested here.

## Six-round synthetic benchmark

Median milliseconds for resize, pixel extraction and explicit result close:

| Case | Native | v1.0.3 | Candidate |
| --- | ---: | ---: | ---: |
| Solid downscale | 160.137 | 162.224 | 125.004 |
| Varied downscale | 151.289 | 133.421 | 126.963 |
| Strong downscale | 112.890 | 94.125 | 84.116 |
| Single nonopaque pixel | 162.939 | 181.769 | 168.300 |
| Mixed alpha upscale | 39.429 | 40.535 | 40.156 |
| Opaque upscale | 26.252 | 22.770 | 22.744 |

All six cases matched native Pillow output pixels and preserved source pixels.
The last cases overlapped a separate stability benchmark, so treat these local
timings as preliminary rather than a controlled hardware acceptance result.
The existing 200-cycle stability benchmark completed with zero descriptor and
thread growth and rounded net RSS growth of +0.00 MiB. That is not an isolated
peak RSS measurement. Transparent large images still pay an alpha scan cost;
there is no universal speedup guarantee. No real photos, databases or GPIO
were used for the synthetic resize comparison. Deployment-machine timings,
peak memory comparison and actual GUI behavior remain to be checked before
release. No dependency, configuration or schema changes are required.
