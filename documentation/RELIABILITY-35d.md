# Phase 35d — Database schema validation

Manual database copy now checks all expected columns in pictures, grp_name, person, people and groups before atomic replacement. Existing integrity checking remains. Regression test verifies missing groups table leaves destination unchanged. Older databases missing auxiliary tables are rejected; constraints, indexes, types and foreign keys are not validated. Scheduled backups and remote imports are unchanged.

Verification: 346 tests passed in 4.539 seconds; 3063 statements and 830 branches, all covered. Live hardware not tested.
