# Phase 36g — Regression and maintainability assessment

Phase 36a–f simplified metadata logging, SQL execution, transition conditions, notification state, database helpers and browser event registration. No production changes in 36g.

Python: `python -m coverage run -m unittest discover -s tests` — 348 tests passed in 4.650s. `python -m coverage report` — 3066 statements, 830 branches, zero misses or partial branches (100%). Compared with reported 35g baseline: seven fewer statements and four fewer branches.

JavaScript: `node --test tests/*.test.js` — 18 passed, one failed because Express is not installed (navigation HTTP integration). Live browser and hardware not verified.

Benchmarks (ms): anniversary query without/with indexes 3.387/0.138; regular selection 69.005/56.804; timestamp conversion reference/optimized 77.082/21.176; RGB brightness 58.447/54.844. These are reference comparisons, not Phase 36 speedups.

`python benchmark_stability.py --iterations 200`: RSS MiB at cycles 0/50/100/150/200: 105.39/105.41/105.42/105.42/105.42 (rounded samples; benchmark reports net +0.02 MiB). Four file descriptors and ten threads throughout. Headless workload only; multi-day stability not established.

Recommended next step: validate the full HTTP integration suite on the installed system and exercise navigation, rotation, restart and shutdown before further refactoring.
