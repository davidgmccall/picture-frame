# Phase 29i final regression

324 tests passed in 4.280 seconds. Coverage: 2944 statements, 790 branches, zero misses or partial branches.

30 consecutive runs of test_thread_regression.py passed.

## Sequential benchmarks

```text
Raw SQLite connection + select 1: 0.023 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.110 ms median (20 runs)
Public anniversary query: 1.099 ms median (20 runs)
Public regular selection query (all rows): 58.057 ms median (20 runs)
Public regular selection query (one row): 1.618 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 150.972 ms median (20 runs)
Background color 4000x3000: 0.274 ms median (20 runs)
JPEG load + brightness + RGBA: 73.049 ms median (20 runs)
Timestamp conversion (20000 standard values): reference 77.623 ms, optimized 20.538 ms (3.78x, 7 paired runs)
Opaque RGBA resize (including pixel extraction): reference 142.395 ms, optimized 137.640 ms (1.03x, 7 paired runs)
RGB brightness (including pixel extraction): reference 56.193 ms, optimized 47.356 ms (1.19x, 7 paired runs)
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.4       54.0
resize                139.4      218.1       78.7
collage-4             139.4      344.4      205.0
collage-5             139.4      392.9      253.5
    Cycles      RSS MiB      FDs  Threads
         0       105.38        4       10
        50       105.40        4       10
       100       105.41        4       10
       150       105.41        4       10
       200       105.41        4       10
Net RSS change: +0.03 MiB; FD change: +0
Peak sampled RSS growth: +0.03 MiB; peak FD growth: +0; peak thread growth: +0
```

Headless synthetic workloads; live GUI and hardware not verified. No production changes in this phase. Timing differences are not proof of performance regressions or improvements.
