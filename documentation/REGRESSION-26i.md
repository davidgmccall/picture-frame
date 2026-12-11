# Phase 26i regression
295 tests passed in 2.852s; 2937 statements, 10 missed, 792 branches, 19 partial, 99% coverage. HTML, compilation and bash syntax passed.
Benchmarks run sequentially. Live GUI and hardware not tested.
```
Raw SQLite connection + select 1: 0.024 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.112 ms median (20 runs)
Public anniversary query: 2.636 ms median (20 runs)
Public regular selection query (all rows): 157.499 ms median (20 runs)
Public regular selection query (one row): 1.683 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 146.870 ms median (20 runs)
Background color 4000x3000: 0.266 ms median (20 runs)
JPEG load + brightness + RGBA: 71.902 ms median (20 runs)
```
```
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.4       54.0
resize                139.4      218.1       78.8
collage-4             139.4      344.4      205.0
collage-5             139.4      392.9      253.5
```
```
    Cycles      RSS MiB      FDs  Threads
         0       109.45        4       10
        50       109.47        4       10
       100       109.48        4       10
       150       109.48        4       10
       200       109.48        4       10
Net RSS change: +0.03 MiB; FD change: +0
Peak sampled RSS growth: +0.03 MiB; peak FD growth: +0; peak thread growth: +0
```
