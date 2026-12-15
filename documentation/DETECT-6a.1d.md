# DETECT-6a.1d — Final database coverage and full Python verification

The previous full report identified three missing statements in `picturesDB5.py`
(487–488 and 1466) and partial branches at 486, 1062, and 1464. The new tests
exercise explicit legacy excluded-format maintenance, the missing-photo compatibility
call without a logger, and the early return for a legacy remote catalog. The cleanup
fixture is disposable; normal scanner and display behavior remain unchanged.

No production code or coverage configuration is changed. The installer snapshots
tracked and nonignored candidate files, stages the two new files in a private
checkout, runs the existing full Python CI verification including pinned Pushover,
and requires zero missing statements and branches in the resulting coverage JSON.
It installs only the tested documentation and test file if the live manifest has not
changed. Conflicting destination files are never overwritten. No Git staging or
release publication is performed. CI dependency-lock validation under Python 3.13
and final fleet/release qualification are separate gates.
