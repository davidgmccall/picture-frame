# Phase 35c: Image selection progress monitoring

The persistent image selection worker records a monotonic heartbeat before each selection attempt. GUI polling checks progress while selection is pending and resets the timer when idle. A warning is emitted once per stall episode after 120 seconds; subsequent progress rearms the warning. No worker restart is attempted. Repeated unsuccessful selection attempts count as progress. A stalled GUI cannot report a stall, and a terminated worker with pending work may also generate a progress warning.

Validation: 346 Python tests passed in 4.356 seconds; 3059 statements and 830 branches, all covered. Live hardware and HTTP integration were not tested.
