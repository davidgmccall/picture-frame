# Phase 37a — Test quality audit

Reviewed test organization and mock usage, focusing on the web transport boundary. Existing read tests already use OS pipes; write tests primarily verify mocked calls. Added a real pipe round-trip test exercising both production transport helpers, UTF-8, FIFO ordering, empty nonblocking reads and a disconnected reader. Retained mock tests for precise failure injection and flush verification. No production changes.

Validation: `python -m coverage run -m unittest discover -s tests` — 349 tests passed in 4.258 seconds; 3066 statements and 830 branches, zero misses (100%). Previous baseline: 348 tests. Benchmarks and HTTP integration were not rerun. This is a targeted audit, not a comprehensive review of every assertion or mock. Next: database integration tests (37b).
