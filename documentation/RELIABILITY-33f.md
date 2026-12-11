# Phase 33f — Resource stability

Reconstructed Phase 31h full archive plus Phase 32 and 33 updates through 33e.1.
The nonblocking pipe reader retained incomplete lines indefinitely after EOF. Clear the pending buffer on EOF without executing an incomplete command. Complete newline-terminated commands are unchanged. Regression uses a real pipe and 100 repeated EOF reads. This does not bound incomplete lines while a writer is still connected.

Baseline: 336 tests, 2966 statements, 798 branches, 100% coverage. After: 337 tests in 4.006s, 2969 statements, 800 branches, zero missed statements or partial branches, 100% coverage.

Headless benchmark_stability.py --iterations 200 completed before and after. Both runs: RSS 105.38 to 105.40 MiB, 4 file descriptors and 10 threads unchanged. Samples do not establish absence of transient growth or live application leaks. No real GUI, hardware, HTTP integration or multi-day soak performed. No measurable resource improvement in this workload; EOF fix is a defensive cleanup.
