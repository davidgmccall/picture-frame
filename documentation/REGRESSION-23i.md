# Phase 23i regression
Python 3.13.5
274 tests passed in 2.723s. Three concurrency tests passed in each of 30 runs.

## Coverage
```text
Name                                    Stmts   Miss Branch BrPart  Cover   Missing
-----------------------------------------------------------------------------------
envconfigparser/__init__.py                 2      0      0      0   100%
envconfigparser/parser.py                  64      0     32      0   100%
openweather/__init__.py                     2      0      0      0   100%
openweather/client.py                      32      0      0      0   100%
picture-frame.py                         1395      8    378     16    99%   61-62, 121, 124, 556->582, 558->582, 578->582, 714->716, 718->720, 764->exit, 907->914, 1007->1011, 1011->1014, 1036->1035, 1094, 1132->1136, 1148->1153, 1264->1267, 1864-1865, 1888
pictureframe/__init__.py                    0      0      0      0   100%
pictureframe/application_lifecycle.py      40      0     14      0   100%
pictureframe/configuration.py              42      0     14      0   100%
pictureframe/diagnostics.py                27      0     10      0   100%
pictureframe/display_utils.py              19      0     12      0   100%
pictureframe/gui_menus.py                 181      0     28      0   100%
pictureframe/image_processing.py           72      0     18      0   100%
pictureframe/image_transitions.py          62      0     22      0   100%
pictureframe/optional_hardware.py          19      0      2      0   100%
pictureframe/picture_messaging.py          40      0      8      0   100%
pictureframe/push_notifications.py         12      0      2      0   100%
pictureframe/web_server.py                 36      0      8      0   100%
picturesDB5.py                            550      5    160      5    99%   29-30, 90, 737->exit, 740->739, 748->751, 971, 1106
tkdialogs/__init__.py                       2      0      0      0   100%
tkdialogs/dialogs.py                      128      0     20      0   100%
unbuflogger/__init__.py                     2      0      0      0   100%
unbuflogger/logger.py                     160      0     52      2    99%   65->67, 70->72
-----------------------------------------------------------------------------------
TOTAL                                    2887     13    780     23    99%
```
## Benchmarks
```text
Raw SQLite connection + select 1: 0.023 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.111 ms median (20 runs)
Public anniversary query: 2.704 ms median (20 runs)
Public regular selection query (all rows): 153.950 ms median (20 runs)
Public regular selection query (one row): 1.633 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 151.699 ms median (20 runs)
Background color 4000x3000: 0.265 ms median (20 runs)
JPEG load + brightness + RGBA: 74.596 ms median (20 runs)
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.3      193.3       54.0
resize                139.4      218.0       78.6
collage-4             139.3      344.2      205.0
collage-5             139.4      392.9      253.5
    Cycles      RSS MiB      FDs
         0       117.05        4
        50       117.06        4
       100       117.07        4
       150       117.07        4
       200       117.07        4
Net RSS change: +0.02 MiB; FD change: +0
Scanner before (23f):
500 files: 0.715s median; connections [503, 503, 503]; samples [0.7699434559999645, 0.715205288001016, 0.6915839200009941]
Scanner after (23i):
500 files: 0.637s median; connections [1, 1, 1]; samples [0.7147348059988872, 0.6371825360001822, 0.6228657809988363]
```
Scanner: 500 empty JPEG placeholders, mocked metadata, fresh temporary databases, IMPORT_DIR disabled, three runs per version. Historical frame benchmarks in REGRESSION-22i.md were not same-session measurements. No live GUI, hardware or external services tested. No production changes. HTML coverage, compilation and Bash syntax checks passed.
