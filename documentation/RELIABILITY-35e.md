# Phase 35e — Notification rate limiting

For reporters with a repeat interval enabled, track successful notifications in chronological order. Expire entries after the configured interval and suppress identical messages even when other errors intervene. Allow at most ten successful notifications per rolling interval per reporter. The main application uses 300 seconds; database reporter behavior remains unchanged. Local logging and retry after delivery failure are preserved. Tracking holds at most ten messages under serial execution. Concurrent calls are not synchronized; this is not a strict cross-thread or process-wide quota. Failed deliveries are not counted.

Regression: 347 Python tests passed in 4.371 seconds; 3067 statements and 834 branches, all covered. Live Pushover delivery not tested.
