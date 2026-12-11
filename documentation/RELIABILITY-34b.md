# Phase 34b — Worker termination diagnostics

The persistent determineNextImage thread is checked during GUI polling. An unexpected termination is logged once per worker; absent workers and live workers do not generate warnings. The existing shutdown guard prevents checks after shutdown begins. Database export and web health checks are finite jobs, so their normal termination is not treated as a fault.

This does not detect a live but blocked worker or restart workers. No web protocol changes.

Validation: 339 Python tests passed in 4.528 seconds; 2,998 statements and 806 branches, all covered. Live hardware not tested.
