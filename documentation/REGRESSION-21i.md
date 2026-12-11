# Phase 21i regression report

Python 3.13.5: 256 tests passed in 2.706 s; coverage 98% (2902 statements, 25 missed, 806 branches, 31 partial). HTML, compileall and Bash syntax passed. No production changes from 21h.

Median milliseconds (20 iterations), historical 20j versus fresh serial 21i benchmark:

| Operation | 20j | 21i |
|---|---:|---:|
| Application connection | 0.110 | 0.106 |
| Anniversary query | 2.487 | 2.546 |
| Regular query all rows | 154.410 | 147.531 |
| Regular query one row | 1.863 | 1.608 |
| Resize | 151.440 | 154.159 |
| Background color | 72.582 | 76.369 |
| JPEG load | 80.973 | 81.745 |

Memory benchmark: background peak 185.5 MiB, thumbnail 193.5 MiB, resize 218.1 MiB, collage4 344.5 MiB, collage5 392.9 MiB. Stability benchmark 200 cycles: RSS 109.39 to 109.41 MiB, four descriptors throughout. Memory and stability benchmarks ran concurrently with initial timing benchmark; timing was rerun separately. Historical baseline was not rerun. Repeated concurrency command timed out; no claim of completed stress test. Live GUI and hardware not tested.
