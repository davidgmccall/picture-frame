# Phase 36e — Database helper simplification

Simplified the history boundary return in prior() and consolidated date formatting in get_num_new_past_days(). SQL, locking, history limits and missing-row handling are unchanged.

Validation: python -m coverage run -m unittest discover -s tests; python -m coverage report. 348 tests passed in 4.543 seconds; 3066 statements and 830 branches, none missed. Live hardware, HTTP integration and performance benchmarks were not retested.
