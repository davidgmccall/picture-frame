# Phase 14b — Optional Pushover integration

The shared notification adapter defaults duplicate-triggered exit to false, preserves explicit keyword and positional options, and isolates ordinary exceptions and SystemExit during import and sending. KeyboardInterrupt remains propagating. Warning messages omit exception details and credentials. Missing optional modules remain silently optional. All three disable flags bypass import.

Validation: 368 Python tests passed, 3,184 statements and 868 branches at 100% coverage. Notification tests mock the backend; no live API test was performed. JavaScript and physical frame operation were not tested in this phase. The adapter does not change the backend's own logging or guarantee delivery.
