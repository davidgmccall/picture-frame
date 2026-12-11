# Phase 25i final regression
295 tests passed in 2.935 seconds; coverage 2957 statements, 10 missed, 792 branches, 19 partial, 99%. HTML, compileall and bash syntax passed.
Benchmarks ran concurrently; timing comparisons are indicative only. No live GUI or hardware validation.

## frame
```
Raw SQLite connection + select 1: 0.042 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.171 ms median (20 runs)
Public anniversary query: 2.956 ms median (20 runs)
Public regular selection query (all rows): 155.285 ms median (20 runs)
Public regular selection query (one row): 1.654 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 151.453 ms median (20 runs)
Background color 4000x3000: 0.276 ms median (20 runs)
JPEG load + brightness + RGBA: 71.440 ms median (20 runs)
```

## memory
```
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.5       54.1
resize                139.4      218.0       78.6
collage-4             139.4      344.5      205.1
collage-5             139.4      392.9      253.5
```

## stability
```
    Cycles      RSS MiB      FDs  Threads
         0       109.44        4       10
        50       109.46        4       10
       100       109.46        4       10
       150       109.46        4       10
       200       109.46        4       10
Net RSS change: +0.03 MiB; FD change: +0
Peak sampled RSS growth: +0.03 MiB; peak FD growth: +0; peak thread growth: +0
```
