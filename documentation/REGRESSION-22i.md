# Phase 22i regression

Python 3.13.5. 264 tests passed in 2.498 seconds; 30 runs of the three thread regression tests passed.

## Coverage

```text
Name                                    Stmts   Miss Branch BrPart  Cover   Missing
-----------------------------------------------------------------------------------
envconfigparser/__init__.py                 2      0      0      0   100%
envconfigparser/parser.py                  64      0     32      0   100%
openweather/__init__.py                     2      0      0      0   100%
openweather/client.py                      32      0      0      0   100%
picture-frame.py                         1388      8    376     16    99%   61-62, 121, 124, 556->582, 558->582, 578->582, 709->711, 713->715, 759->exit, 902->909, 1002->1006, 1006->1009, 1031->1030, 1089, 1127->1131, 1143->1148, 1259->1262, 1855-1856, 1879
pictureframe/__init__.py                    0      0      0      0   100%
pictureframe/application_lifecycle.py      40      0     14      0   100%
pictureframe/configuration.py              42      0     14      0   100%
pictureframe/diagnostics.py                27      0     10      0   100%
pictureframe/display_utils.py              19      0     12      0   100%
pictureframe/gui_menus.py                 181      0     28      0   100%
pictureframe/image_processing.py           69      0     18      0   100%
pictureframe/image_transitions.py          63      0     22      0   100%
pictureframe/optional_hardware.py          19      0      2      0   100%
pictureframe/picture_messaging.py          40      0      8      0   100%
pictureframe/push_notifications.py         12      0      2      0   100%
pictureframe/web_server.py                 36      0      8      0   100%
picturesDB5.py                            550      8    156      6    98%   29-30, 90, 737->exit, 740->739, 748->751, 880->882, 964, 986-991, 1102
tkdialogs/__init__.py                       2      0      0      0   100%
tkdialogs/dialogs.py                      128      0     20      0   100%
unbuflogger/__init__.py                     2      0      0      0   100%
unbuflogger/logger.py                     160      0     52      2    99%   65->67, 70->72
-----------------------------------------------------------------------------------
TOTAL                                    2878     16    774     24    99%
```

## Benchmarks

```text
Raw SQLite connection + select 1: 0.022 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.105 ms median (20 runs)
Public anniversary query: 2.547 ms median (20 runs)
Public regular selection query (all rows): 148.381 ms median (20 runs)
Public regular selection query (one row): 1.661 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 153.378 ms median (20 runs)
Background color 4000x3000: 0.383 ms median (20 runs)
JPEG load + brightness + RGBA: 71.340 ms median (20 runs)
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.3      193.5       54.1
resize                139.4      218.1       78.8
collage-4             139.4      344.5      205.1
collage-5             139.4      392.9      253.5
    Cycles      RSS MiB      FDs
         0       116.93        4
        50       116.95        4
       100       116.96        4
       150       116.96        4
       200       116.96        4
Net RSS change: +0.03 MiB; FD change: +0
```

Compilation, Bash syntax and HTML coverage generation passed. GUI, hardware and external services not exercised. No production changes. Historical comparisons are not same-session measurements.
