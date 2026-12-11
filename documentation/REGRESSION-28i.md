# Phase 28i final regression

321 tests passed in 4.229 seconds. Coverage: 2935 statements, 788 branches, zero misses or partial branches.

30 consecutive runs of test_thread_regression.py passed.

## Sequential benchmarks

```text
Raw SQLite connection + select 1: 0.023 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.105 ms median (20 runs)
Public anniversary query: 1.048 ms median (20 runs)
Public regular selection query (all rows): 56.698 ms median (20 runs)
Public regular selection query (one row): 1.646 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 146.672 ms median (20 runs)
Background color 4000x3000: 0.273 ms median (20 runs)
JPEG load + brightness + RGBA: 69.986 ms median (20 runs)
Timestamp conversion (20000 standard values): reference 77.902 ms, optimized 20.917 ms (3.72x, 7 paired runs)
Opaque RGBA resize (including pixel extraction): reference 146.056 ms, optimized 142.642 ms (1.02x, 7 paired runs)
RGB brightness (including pixel extraction): reference 56.030 ms, optimized 48.006 ms (1.17x, 7 paired runs)
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.5       54.1
resize                139.4      218.1       78.7
collage-4             139.4      344.4      205.0
collage-5             139.4      392.9      253.5
    Cycles      RSS MiB      FDs  Threads
         0       105.37        4       10
        50       105.39        4       10
       100       105.40        4       10
       150       105.40        4       10
       200       105.40        4       10
Net RSS change: +0.03 MiB; FD change: +0
Peak sampled RSS growth: +0.03 MiB; peak FD growth: +0; peak thread growth: +0
```

Headless synthetic workloads; live GUI and hardware not verified. No production changes.
