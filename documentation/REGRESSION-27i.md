# Phase 27i final regression

No production changes from 27h. Python Python 3.13.5

303 tests passed in 2.957 seconds. Coverage: 2963 statements, 10 missed, 808 branches, 20 partial, 99%.

## Sequential benchmark results

```text
Raw SQLite connection + select 1: 0.024 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.109 ms median (20 runs)
Public anniversary query: 1.048 ms median (20 runs)
Public regular selection query (all rows): 56.800 ms median (20 runs)
Public regular selection query (one row): 1.582 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 152.336 ms median (20 runs)
Background color 4000x3000: 0.274 ms median (20 runs)
JPEG load + brightness + RGBA: 67.338 ms median (20 runs)
Timestamp conversion (20000 standard values): reference 76.214 ms, optimized 20.778 ms (3.67x, 7 paired runs)
Opaque RGBA resize (including pixel extraction): reference 146.609 ms, optimized 141.761 ms (1.03x, 7 paired runs)
RGB brightness (including pixel extraction): reference 53.531 ms, optimized 46.937 ms (1.14x, 7 paired runs)
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.5       54.1
resize                139.4      218.1       78.7
collage-4             139.3      344.2      205.0
collage-5             139.4      392.9      253.5
    Cycles      RSS MiB      FDs  Threads
         0       108.26        4       10
        50       108.29        4       10
       100       108.29        4       10
       150       108.30        4       10
       200       108.30        4       10
Net RSS change: +0.04 MiB; FD change: +0
Peak sampled RSS growth: +0.04 MiB; peak FD growth: +0; peak thread growth: +0
```

Synthetic headless workloads; no live GUI or hardware validation. Memory benchmark does not isolate phase 27c. Paired image timings include pixel extraction. No fixed timing thresholds.
