# Phase 19j final validation

Synthetic 20,000-row database, corrected transaction in both versions. Baseline uses all-row selection; final uses one-row selection. JPEG factor 0.8. No live GUI tested.

## Phase 18j
```text
Raw SQLite connection + select 1: 0.025 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.133 ms median (20 runs)
Public anniversary query: 4.597 ms median (20 runs)
Public regular selection query (all rows): 157.570 ms median (20 runs)
Anniversary query plan: [(3, 0, 0, 'SCAN pictures'), (27, 0, 0, 'USE TEMP B-TREE FOR ORDER BY')]
Resize 4000x3000 to 1920x1440: 148.730 ms median (20 runs)
Background color 4000x3000: 93.054 ms median (20 runs)
JPEG load + brightness + RGBA: 81.284 ms median (20 runs)
```

## Phase 19j
```text
Raw SQLite connection + select 1: 0.022 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.107 ms median (20 runs)
Public anniversary query: 2.649 ms median (20 runs)
Public regular selection query (all rows): 153.990 ms median (20 runs)
Public regular selection query (one row): 1.628 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 147.602 ms median (20 runs)
Background color 4000x3000: 71.559 ms median (20 runs)
JPEG load + brightness + RGBA: 84.673 ms median (20 runs)
```

## Coverage
```text
Name                     Stmts   Miss Branch BrPart  Cover   Missing
--------------------------------------------------------------------
frame_animation.py          53      0     20      0   100%
frame_config.py             41      0     14      0   100%
frame_dialogs.py           128      0     20      0   100%
frame_image.py              45      0     12      0   100%
frame_lifecycle.py          17      0      4      0   100%
frame_logging.py            27      0     10      0   100%
frame_menu.py              181      0     28      0   100%
frame_messaging.py          40      0      8      0   100%
frame_notifications.py       8      0      2      0   100%
frame_utils.py              19      0     12      0   100%
frame_weather.py            30      0      0      0   100%
frame_web.py                31      0      8      0   100%
picture-frame.py          1341     18    374     21    98%   55-56, 115, 118, 538->564, 540->564, 560->564, 673->675, 677->679, 688, 721->exit, 864->914, 870, 906->914, 964->968, 968->971, 1012, 1048->1052, 1064->1069, 1115, 1169->1172, 1177->1180, 1181-1184, 1737-1739, 1793-1794, 1817
picturesDB5.py             511      6    148      6    98%   77, 698->exit, 701->700, 709->712, 841->843, 925, 947-952, 1063
--------------------------------------------------------------------
TOTAL                     2472     24    660     27    98%
```
214 tests passed in 1.829 seconds.

## Memory
```text
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      185.5       46.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.5       54.1
resize                139.5      218.0       78.5
collage-4             139.5      344.5      204.9
collage-5             139.5      392.9      253.4
```
Memory suite was completed in separate invocations after the combined command timed out. Synthetic collage buffers, not live GUI.
