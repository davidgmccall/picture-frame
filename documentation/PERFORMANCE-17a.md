# Phase 17a — RGBA resize investigation

Baseline: Picture-frame v1.0.3, commit `f8ec7f3058b63a36de3dce8d1441a81e1d80e958`.

## Scope

Benchmark-only increment: no production code or dependencies are changed.
The existing implementation checks extrema of all four RGBA channels before
converting opaque images to RGB, resizing, and converting back to RGBA.
The candidate checks only the extracted alpha channel, then takes the same
RGB path when fully opaque. Both candidates use Pillow's native RGBA resize
for nonopaque inputs. All paths use BILINEAR resampling. Alpha extraction
allocates an additional single-channel image which is promptly closed.
No private Pillow API or cached assumption about image opacity is used.

Run from the repository root:

```bash
python3 -m benchmarks.benchmark_rgba_resize --rounds 9
```

Six synthetic cases include solid and seeded random opaque images, a strong
downscale, a single nonopaque pixel, and mixed-alpha and opaque upscales.
The benchmark checks output mode, dimensions, every output pixel, output
ownership, and source pixel preservation before measuring. Inputs are
constructed outside timing. Each method is warmed by the correctness check;
method order rotates between rounds. Resize-only timings include closing the
result. Separate timings include pixel extraction, as in benchmark_frame.
Opacity detection is measured separately. Min/max accompany medians to help
identify unstable timings. No real photos or database are accessed.

## Recorded preliminary local results

Python 3.13.5, Pillow 12.3.0, x86_64, six rounds. Median milliseconds,
resize plus pixel extraction and closing:

| Case | Native | Current | Alpha-only |
| --- | ---: | ---: | ---: |
| Solid downscale | 135.729 | 139.666 | 118.558 |
| Varied downscale | 132.375 | 118.509 | 111.080 |
| Strong downscale | 105.393 | 89.349 | 86.535 |
| Single nonopaque pixel | 148.118 | 163.598 | 171.902 |
| Mixed alpha upscale | 37.920 | 38.340 | 38.149 |
| Opaque upscale | 26.412 | 23.593 | 23.282 |

All compared pixels matched and source pixels were preserved in all six
cases. For the solid 4000x3000 image, opacity detection alone was 38.579 ms
(all channels) versus 9.699 ms (alpha-only). For the varied opaque image,
it was 18.791 versus 9.856 ms. These results suggest the opacity test is a
material cost, but do not establish a universal speedup. Nonopaque large
images still pay detection costs before falling back to native resizing.

## Next decision

Repeat on the deployment machine, including the existing broader frame
benchmark, before selecting an implementation. Consider native resizing as
the simpler alternative when results do not show a repeatable gain. Do not
adopt a path that sacrifices transparency handling or exact output pixels.
The synthetic benchmark is not a proof of equivalence for all images, nor a
measurement of end-to-end GUI responsiveness, peak memory or Raspberry Pi
performance. New production code will require dedicated regression and
resource stability tests. The full regression suite was not rerun for this
benchmark-only increment.
