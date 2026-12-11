# Phase 37g — Final regression and test quality assessment

Documentation-only update; no production or test code changes.

## Python regression

`python -m coverage run -m unittest discover -s tests` passed 359 tests in 4.720 seconds. Coverage: 3,143 statements, 848 branches, zero missed statements or branches (100%). Phase 36g baseline: 348 tests, 3,066 statements, 830 branches.

Phase 37 added real pipe and Node subprocess tests, SQLite WAL snapshot tests, Pillow pixel tests, corrupt-image cache and count tests, missing-record deletion tests, and concurrent GUI queue tests.

## Benchmarks

All four benchmark modules exited successfully. These are measurements in the test environment, not target hardware performance guarantees.

### frame

```text
Raw SQLite connection + select 1: 0.022 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.116 ms median (20 runs)
Public anniversary query: 1.086 ms median (20 runs)
Public regular selection query (all rows): 58.016 ms median (20 runs)
Public regular selection query (one row): 1.608 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 150.378 ms median (20 runs)
Background color 4000x3000: 0.279 ms median (20 runs)
JPEG load + brightness + RGBA: 67.991 ms median (20 runs)
Timestamp conversion (20000 standard values): reference 75.610 ms, optimized 20.847 ms (3.63x, 7 paired runs)
Opaque RGBA resize (including pixel extraction): reference 147.663 ms, optimized 139.799 ms (1.06x, 7 paired runs)
RGB brightness (including pixel extraction): reference 57.374 ms, optimized 50.063 ms (1.15x, 7 paired runs)
```

### indexes

```text
Without indexes
Anniversary 3.560 ms 122 rows [(3, 0, 0, 'SCAN pictures'), (27, 0, 0, 'USE TEMP B-TREE FOR ORDER BY')]
Regular 68.512 ms 45000 rows [(3, 0, 0, 'SCAN pictures'), (23, 0, 0, 'USE TEMP B-TREE FOR ORDER BY')]
With indexes
Anniversary 0.137 ms 122 rows [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Regular 56.642 ms 45000 rows [(4, 0, 0, 'SCAN pictures USING INDEX pictures_eligible_idx')]
```

### memory

```text
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.3      231.3       92.0
background-new        139.3      139.4        0.1
thumbnail-old         139.3      239.1       99.9
thumbnail-new         139.3      193.4       54.1
resize                139.3      218.0       78.8
collage-4             139.4      344.5      205.1
collage-5             139.3      392.8      253.5
```

### stability

```text
    Cycles      RSS MiB      FDs  Threads
         0       108.12        4       10
        50       108.13        4       10
       100       108.14        4       10
       150       108.14        4       10
       200       108.14        4       10
Net RSS change: +0.02 MiB; FD change: +0
Peak sampled RSS growth: +0.02 MiB; peak FD growth: +0; peak thread growth: +0
```

## JavaScript

18 of 19 tests passed; HTTP integration failed because Express is unavailable. Coverage is incomplete: 57.18% lines, 99.01% branches, 70.59% functions. Run `npm ci` if dependencies are absent, then `npm run coverage` in webserver on the target installation.

## Remaining verification

- Full Express HTTP integration and browser-to-GUI command flow.
- Live Tkinter rendering and target hardware behavior.
- Simultaneous queue production and consumption, beyond the existing concurrent producer test.
- Longer resource stability runs and comparable historical benchmark measurements before asserting performance changes.

Python regression and synthetic benchmarks passed; full cross-stack regression is not yet verified.
