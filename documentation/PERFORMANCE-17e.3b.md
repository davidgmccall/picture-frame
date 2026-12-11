# Phase 17e.3b — Production web PNG optimization

## Decision

Phase 17e.3a measurements on clevo (Python 3.14.4, Pillow 12.1.1)
showed combined improvements of 1.24–1.53x for the principal opaque
workloads. The user confirmed that encoded PNG bytes need not be identical.
Use compression level 1 for both thumbnail and full-size web PNG output,
replacing the ineffective PNG quality=55 option. Keep the existing EXIF
stripping, output format, mode, dimensions, and decoded pixels and other
metadata behavior. The PNG payload and its hash can change; no browser
cache or publication logic changes are included.

Opaque RGBA thumbnails use RGB bicubic resizing without reducing_gap,
then convert back to RGBA. This matches the existing Pillow premultiplied
RGBA resizing path, which does not forward reducing_gap. Check opacity
using only the alpha channel and close it before allocating the RGB copy.
Close the RGB and resized RGB intermediates before PNG encoding. Images
with non-opaque alpha or a transparency key use the native path. The
transparency-key guard avoids introducing transparent pixels during the
RGB-to-RGBA conversion. Other modes retain native resizing. The display
resize helper and MMS JPEG path are deliberately unchanged. No upscaling,
new caches, or retained image references are introduced.

## Verification

Local Python 3.13.5 / Pillow 12.3.0. All 35 focused image-processing
unit tests passed. Three new tests cover opaque pixel and metadata
comparisons (including transparency keys, full-size exports, and extreme
aspect ratios), temporary-image disposal before PNG encoding and on save
failure, and conversion failure cleanup. The existing save-failure
expectation now checks compress_level=1.

The reconstructed application tree (prior phase archives, accepted
restart/animation patches, source-monitor and Pushover sources from
prior packaging increments, offline Pushover fixture) passed 435 Python
tests with no skips, 3458 statements and 970 branches, 100% coverage.
This is not a fresh checkout of the released tree. The JavaScript suite
was not rerun locally. Expected clevo statement count: 3451, based on the
previous 3442 and the nine additional executable statements.

The benchmark now compares actual production `current` against frozen
pre-change `native`, plus the prior experimental candidates. It checks
format, mode, size, decoded pixel hashes and decoded metadata, not encoded
PNG bytes. Reports use native file size and timing as denominators.

| Local case | Native ms | Current ms | Speedup | PNG size change |
|---|---:|---:|---:|---:|
| 6 MP opaque thumbnail | 129.886 | 90.608 | 1.43x | +4.64% |
| 6 MP mixed thumbnail | 148.023 | 124.068 | 1.19x | +6.03% |
| 6 MP RGB thumbnail | 49.367 | 48.291 | 1.02x | +0.54% |
| Noise opaque thumbnail | 73.248 | 53.498 | 1.37x | +3.96% |
| Noise opaque full | 198.225 | 166.999 | 1.19x | +1.09% |
| Noise mixed full | 227.550 | 193.152 | 1.18x | +1.28% |
| Noise RGB full | 129.121 | 115.035 | 1.12x | -0.11% |
| Unscaled opaque thumbnail | 59.928 | 38.516 | 1.56x | +4.53% |

Three measured rounds for 6 MP and opaque/mixed noise, two for RGB noise
and unscaled/extreme aspect ratios. A grouped command timed out after
finishing opaque/mixed noise comparisons; the RGB noise and remaining
cases were then run separately and passed. Synthetic data only; file size
changes and speedups are workload dependent. The MMS reorder experiment
remains exploratory only. No provider calls or live MMS tests were made.
Peak RSS and network transfer cost remain to be investigated; no hard
performance thresholds are imposed. Collage EPS directory consistency
remains a separate investigation.
