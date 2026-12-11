# Phase 24i regression results

Python 3.13.5. 281 tests passed in 3.153 seconds. Coverage: 2913 statements, 10 missed, 780 branches, 20 partial, 99%. HTML, compileall and Bash syntax checks passed.

AST spans: Display constructor 269 to 12 lines; database main 376 to 97 lines. Display methods 115 to 119. Main file lines 1888 to 1868; database file 1106 to 1123.

30 repetitions of the three thread regression tests passed. Baseline benchmark attempt timed out; no same-session comparison available. No live GUI or hardware tests.

```text
Raw SQLite connection + select 1: 0.022 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.107 ms median (20 runs)
Public anniversary query: 2.540 ms median (20 runs)
Public regular selection query (all rows): 166.245 ms median (20 runs)
Public regular selection query (one row): 1.615 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 146.212 ms median (20 runs)
Background color 4000x3000: 0.265 ms median (20 runs)
JPEG load + brightness + RGBA: 71.912 ms median (20 runs)
```

```text
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.5       54.1
resize                139.4      218.0       78.6
collage-4             139.4      344.5      205.1
collage-5             139.4      392.9      253.5
```

```text
    Cycles      RSS MiB      FDs
         0       117.07        4
        50       117.09        4
       100       117.09        4
       150       117.10        4
       200       117.10        4
Net RSS change: +0.03 MiB; FD change: +0
```
