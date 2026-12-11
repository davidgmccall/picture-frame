# Phase 37d.1 — Available image counts

Exclude detected missing and corrupt paths from displayed position and total. Apply exclusions after the 99-image history limit; navigation and database records remain unchanged. Cache entries are revalidated by file metadata and remain bounded to 256 entries. Both display and web use the same count methods.

Validation: Python unittest and coverage; live GUI and HTTP not tested.
