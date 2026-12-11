# Phase 36d — Shared notification limit

Moved the fixed notification limit of 10 from each ExceptionReporter instance to a class constant. Existing notification tracking remains per instance. Retained display attributes used by external GUI and lifecycle helpers.

Validation: 348 Python tests passed in 4.748 seconds; 3070 statements and 832 branches, all covered. Live hardware and HTTP integration not tested.
