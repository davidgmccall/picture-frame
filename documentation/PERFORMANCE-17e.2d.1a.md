# Phase 17e.2d.1a — Allocator diagnostic correction

The clevo Phase 17e.2d.1 log confirms the reference-cycle demonstration and
all 22 animation tests. The native 1000-cycle workload completed, but its
optional malloc_trim report failed the FD count assertion. The prior code
imported ctypes and resolved malloc_trim after establishing the baseline.
This late initialization is a plausible source of the extra FD; the exact
FD target on clevo was not recorded, so causation is not confirmed.

Initialize and exercise malloc_trim once before creating the workload and
recording warmup baselines when --trim is requested. Keep the final trim
and the original strict FD/thread checks. Print baseline and current Linux
FD targets on an FD count mismatch. Trim runs are diagnostic only and should
not be directly compared with untrimmed cold-process measurements. Ordinary
runs do not initialize ctypes or call malloc_trim. Production is unchanged;
retain the previous memory benchmark as the legacy probe control.

Local Python 3.13.5/Pillow 12.3.0/psutil 7.2.2: native, legacy and cleared
1000-cycle runs with --trim all passed, including final FD/thread checks.
Both optimized modes explicitly closed and released all 1000 measured
prepared images after GC; legacy maximum 120 live closed wrappers, cleared
zero. The original probe demo was reproduced. The original FD failure was
not reproduced on this local runtime. Clevo verification remains necessary.
