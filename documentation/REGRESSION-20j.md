# Phase 20j regression report

No production changes from 20i. Python 3.13 headless validation: 241 tests passed in 2.518 s; coverage 98% (2838 statements, 30 missed, 792 branches, 33 partial). The three thread regression tests passed 30 consecutive runs. HTML coverage, compileall and Bash syntax checks passed.

Synthetic benchmarks, median milliseconds over 20 runs, compared with phase 19q:

| Operation | 19q | 20j |
|---|---:|---:|
| Application connection | 0.114 | 0.110 |
| Anniversary query | 2.692 | 2.487 |
| Regular query, all rows | 160.008 | 154.410 |
| Regular query, one row | 1.817 | 1.863 |
| Resize | 153.764 | 151.440 |
| Background color | 78.784 | 72.582 |
| JPEG load | 86.673 | 80.973 |

Peak RSS MiB: four-image collage 344.4 / 344.5; five-image collage 392.9 / 392.9. Background extra RSS 46.1 / 46.0; thumbnail extra RSS 54.1 / 54.0. These are synthetic single-session measurements, not evidence of statistically significant speed changes. An initial combined validation command timed out; separate benchmark reruns completed. Live GUI, hardware and long-running production behavior were not tested.
