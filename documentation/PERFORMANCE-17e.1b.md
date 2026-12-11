# Phase 17e.1b — RGBA brightness production optimization

## Accepted evidence

Phase 17e.1a on the target x86_64 machine (Python 3.14.4, Pillow 12.1.1)
reported 6 MP isolated adjustment at 60.048 ms versus 14.260 ms, and 12 MP
complete loading at 244.854 ms versus 150.748 ms. The 12 MP complete-loading
peak RSS fell from 167.12 to 121.45 MiB. The 100-cycle isolated candidate
benchmark reported 4.22x speedup, matching output hashes and metadata,
and no sampled FD/thread growth. These were candidate measurements, not
measurements of the integrated production version.

## Implementation

- Use the existing bounded RGB brightness table with an identity alpha table
  for non-neutral RGBA brightness factors between zero and two, inclusive.
- Match native Pillow non-neutral Brightness metadata (empty dictionary);
  preserve the existing neutral shortcut's source metadata.
- Return the detached RGBA result directly, avoiding another full-size copy.
- Explicitly close the decoded source, including on failure. Keep the existing
  error callback and unadjusted-image fallback; conversion errors propagate as
  before. Outside the optimized range retain Pillow's existing path.
- Leave RGB, grayscale, palette and other brightness algorithms, and the
  previously accepted resize implementation, unchanged.
- Preserve a separate benchmark baseline with the original valid-file decode,
  brightness table and adjustment behavior. `current` now calls the production
  loader for the load stage and production RGBA helper for the adjustment stage;
  `reuse` is the existing comparison that only avoids redundant conversion.

## Regression verification

Five additional tests exercise exact pixels across all byte values and alpha
levels, factors inside and outside the optimized range, metadata, no additional
conversion, ownership and cleanup on success and failure, and shared bounded
cache behavior. The pre-existing temporary cleanup test now uses a factor
outside the optimized range to continue exercising the native fallback path.

Local reconstructed project, Python 3.13.5 / Pillow 12.3.0: 421 tests discovered,
417 passed, four skipped (optional Pushover fixture not available); 3,411
statements and 952 branches, 100% coverage. An initial reconstruction had an
obsolete embedded Source Monitor dependency; rerunning in the correct project
reconstruction with the newer Source Monitor source resolved those failures.
No project dependency changes are included. The target Python 3.14.4 coverage
statement count is expected to be 3,404 (six additional statements from the
previous 3,398), with 952 branches and 421 tests when the fixture is enabled.
JavaScript code is unchanged and was not rerun locally.

An additional direct pixel check covered 254 factor cases with all 256 alpha
and RGB channel values (including factors extremely close to one), using the
production helper against native Pillow, and passed.

## Local integrated benchmark

6 MP, factor 0.6, five measured cycles after three warmups, one isolated process
per method (Python 3.13.5 / Pillow 12.3.0):

| Stage | Baseline ms | Current ms | Baseline peak RSS MiB | Current peak RSS MiB |
| --- | ---: | ---: | ---: | ---: |
| Full RGBA loading | 62.121 | 56.086 | 163.81 | 140.89 |
| RGBA adjustment | 25.788 | 9.140 | 165.96 | 143.01 |

The RGBA and grayscale final benchmark run passed all output, metadata and
sampled FD/thread checks. The earlier broad 6 MP run completed the JPEG and
RGBA scenarios, but hit the tool execution limit before the grayscale case;
the grayscale and RGBA cases were then run separately with the frozen baseline.
A subsequent small all-case smoke run also reached the limit at grayscale.
Do not interpret the short local timing runs as target-machine acceptance.
Target verification should use repeat trials and the existing offline Pushover
fixture, including sustained and 12 MP measurements. Raspberry Pi hardware
performance remains unmeasured.
