# Phase 33c — Database navigation indexes

Add partial history and review indexes, automatically migrated by the existing schema initialization mechanism. History includes hidden pictures with non-null lastShownTS; review includes show=0. Existing query text is unchanged. Indexes add storage and write maintenance costs. Equal sort keys have no explicit tie-breaker in existing SQL; SQLite may choose a different order among ties.

Regression: 331 tests passed, 2952 statements and 792 branches, 100% coverage. Baseline: 330 tests, 2950 statements, 792 branches, 100%. Added migration and query-plan regression. Hardware and webserver not tested.

Synthetic in-memory SQLite benchmark, 100,000 rows, median of 30 runs in milliseconds, identical results before/after for unique sort keys. Not an end-to-end benchmark.
before 16.2377 [(4, 0, 0, 'SCAN pictures'), (20, 0, 0, 'USE TEMP B-TREE FOR ORDER BY')]
before 4.1035 [(4, 0, 0, 'SCAN pictures'), (20, 0, 0, 'USE TEMP B-TREE FOR ORDER BY')]
after 0.0644 [(5, 0, 0, 'SEARCH pictures USING INDEX pictures_history_idx (lastShownTS>?)')]
after 0.0018 [(5, 0, 0, 'SCAN pictures USING INDEX pictures_review_idx')]
