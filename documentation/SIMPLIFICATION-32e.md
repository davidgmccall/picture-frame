# Phase 32e — Configuration audit

The following INI keys have no active references in the inspected Python, JavaScript or shell source, and are not required by either Python application: AFTER_TIME_HOME, AFTER_TIME_NOT_HOME, DROPBOX_DIR, JSON_FILE, LOG_SIZE, LOG_NUMBER, NUM_IMAGES, IMGUR_CLIENT_ID, IMGUR_CLIENT_SECRET. No references to these keys were found in other INI values. External scripts outside the supplied project were not audited.

Retain WEBSERVER_LOG_FILE (Node server environment setting), FRAME_FILE (database requirement), and named constants with active references. No production Python code or machine-specific INI files are changed by this archive.

Optional local cleanup, after checking external scripts and securing backups (which may contain credentials):

```bash
sed -i.phase32e.bak -E '/^[[:space:]]*(AFTER_TIME_HOME|AFTER_TIME_NOT_HOME|DROPBOX_DIR|JSON_FILE|LOG_SIZE|LOG_NUMBER|NUM_IMAGES|IMGUR_CLIENT_ID|IMGUR_CLIENT_SECRET)[[:space:]]*=/Id' picture-frame.ini picturesDB5.ini
```

Added a regression test verifying that both applications load a minimal configuration without the obsolete options. Python baseline: 326 tests, 2944 statements, 790 branches, 100% coverage. After: 327 tests, same statement and branch counts and 100% coverage. Webserver and physical hardware not retested.
