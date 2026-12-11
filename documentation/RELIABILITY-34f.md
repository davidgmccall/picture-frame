# Phase 34f — Exception notification diagnostics

The main application now suppresses consecutive identical formatted exception notifications for 300 seconds after a successful delivery attempt, using a monotonic clock. Local logging and existing same-object deduplication remain unchanged. Database reporter behavior remains unchanged. Different messages are not suppressed; alternating errors can still generate notifications. Failed notification attempts do not update the cooldown. No synchronization or global notification rate limit is introduced.

Validation: `python -m coverage run -m unittest discover -s tests` — 342 tests passed in 4.411 seconds. `python -m coverage report` — 3024 statements, 816 branches, no misses. Live Pushover delivery and hardware not tested.
