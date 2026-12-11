# Performance audit — Phase 27

Baseline: 295 tests passed in 2.969s; 2937 statements, 10 missed, 792 branches, 19 partial, 99% coverage. No production changes.

## Unprofiled benchmark (20 samples per operation)
Raw SQLite connection + select 1: 0.023 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.106 ms median (20 runs)
Public anniversary query: 2.634 ms median (20 runs)
Public regular selection query (all rows): 159.162 ms median (20 runs)
Public regular selection query (one row): 1.642 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 153.897 ms median (20 runs)
Background color 4000x3000: 0.288 ms median (20 runs)
JPEG load + brightness + RGBA: 71.319 ms median (20 runs)

## cProfile findings
Profiled benchmark took 13.813s; cumulative times overlap. All-row regular query: 8.143s over 21 calls; convert_datetime: 7.509s over 512043 calls; strptime: 5.491s. Resize: 3.488s over 21 calls; load_picture: 1.644s over 21 calls. Profiling overhead makes these unsuitable as direct latency comparisons.

## Priorities
- 27a: evaluate decode/brightness conversion allocations in image_processing.load_picture; preserve alpha, brightness fallback and pixel output.
- 27b: investigate resize_for_display RGBA resampling and temporary allocations; preserve bilinear output or explicitly measure quality differences before changing.
- 27c: inspect original/resized/canvas ownership in createCanvasImages and addCurrentImage; no PNG compression or animation degradation.
- 27d: evaluate strict-compatible fast timestamp parsing in convert_datetime; normal selection already uses choose_older_than (one row), not the expensive all-row query. Preserve legacy formats and transaction semantics.
- 27e: measure Tk canvas coords/itemconfig/tag_raise redundancy; preserve stacking order and smooth animation.
- 27f: inspect worker wakeups and polling, preserve interruptible retries and bounded collage wait.
- 27g: measure synchronous thumbnail PNG publication and weather updates; preserve atomic replacement.
- 27h: add equivalence and resource regression tests.
- 27i: rerun benchmarks sequentially and compare.

Limitations: synthetic solid-color JPEG and 20k-row temporary database; no live Tk, hardware, network or real photo corpus profiling. Profile totals include mock and instrumentation overhead. No memory benchmark rerun in this audit; prior phase measurements are historical. Do not infer live application CPU share from benchmark totals.
