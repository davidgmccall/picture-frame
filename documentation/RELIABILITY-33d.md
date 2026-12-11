# Phase 33d — GUI responsiveness

Bound GUI queue draining to 32 callbacks per poll, retaining FIFO order and checking shutdown before each callback. Pending work remains queued for the next poll. This limits callback count, not execution time; the batch size is a conservative choice, not a measured optimum.

Tests added: batch limit and FIFO ordering; shutdown during callback execution.

Baseline: 331 tests passed in 4.009 seconds, 2952 statements and 792 branches, 100% coverage.
After: 333 tests passed in 4.372 seconds, 2954 statements and 794 branches, 100% coverage.
Validation: python -m coverage run -m unittest discover -s tests; python -m coverage report.
Live GUI, hardware and webserver integration were not tested.
