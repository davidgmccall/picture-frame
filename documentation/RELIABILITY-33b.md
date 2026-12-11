# Phase 33b — Bounded brightness lookup cache

Cache up to 32 immutable RGB brightness lookup tables keyed by factor. Pillow still computes the original rounding on cache misses. No full images are cached; existing image ownership, resizing, collage and web export behavior is unchanged. The tuple pointer storage is approximately 192 KiB on 64-bit Python, plus cache overhead. Existing pixel-equivalence tests and a new cache reuse/eviction-bound test pass.

Baseline: 329 tests, 2946 statements, 792 branches, 100% coverage. After: 330 tests, 2950 statements, 792 branches, 100% coverage. Test runtime 4.154s versus 3.869s (not a controlled performance comparison).

Microbenchmark: best of three timeit runs of 10,000 calls for factor 0.7, uncached table construction 0.237945s, cached lookup 0.000541s. This measures table lookup only, not end-to-end image loading or memory savings. No live GUI, hardware, or webserver tests performed. Cache trades a small bounded memory allocation for reduced repeated computation.
