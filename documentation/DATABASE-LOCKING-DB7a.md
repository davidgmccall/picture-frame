# DB7a — Self-contained transfer snapshots

Normalize the private SQLite online-backup destination to DELETE journal mode before integrity validation and publication. Both `Connection.backup()` and `copy()` use the same helper. The live source is not checkpointed or converted. SQLite online backup captures committed changes, excluding uncommitted writes. A failed normalization or integrity check leaves the previous published file unchanged; the existing error policy and temporary directory cleanup remain intact.

`copy()` is also used for explicit import into the active catalog. DB7a does not make live replacement safe, does not coordinate concurrent destination users, and does not remove or manipulate any existing destination sidecar files. Do not replace a live database or publish over a WAL database with active users. DB7b will address replacement coordination. DB7c will address raw inbox copies and atomic publication. No change to the scanner lock, retry policy, journal mode of active catalogs, or sync configuration.

Tests use disposable catalogs, a controlled single WAL writer, and a separately copied published main file. They do not exercise the upstream WAL-reset race or authorize WAL deployment. Existing DB6 runtime gate remains in effect. Full repository suite and coverage still required.
