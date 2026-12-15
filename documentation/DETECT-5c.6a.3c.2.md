# DETECT-5c.6a.3c.2 — Non-destructive missing-file handling

A local missing path is not evidence of permanent deletion. The scanner no longer
implicitly deletes missing or excluded-format catalog rows, nor infers a rename
from a year/month pathname. A new path is indexed independently. The old path's
metadata, ID, people and history remain intact. The compatibility GUI removal
function returns false without opening SQLite. Display-time failure handling
records host-local availability without calling deletion code.

The scanner publishes the existing host-local availability snapshot for local
legacy as well as synchronized catalogs. Excluded formats are filtered through
that mechanism; returning files are eligible again via its existing recovery
logic. Non-local legacy catalogs retain their previous no-publication behavior.
The low-level explicit legacy removal primitive and its synchronization guards
remain unchanged, with no scanner/GUI call sites. The 6a.3b reviewed removal
procedure remains separate. No new automatic deletion or relocation merge is
authorized. A trustworthy identity for a move must be established separately.

This is shared scanner and display source; the installer is run on clevo only.
Other machines receive source through the existing Dropbox/rclone workflow.
No cron, database schema, notification, synchronization log or runtime release
is changed. Installation tests use disposable catalogs, not production scans.
Source monitoring may restart running displays after the source changes settle.

Installer refuses unknown file versions, checks the previous classifier/cleanup
source, runs targeted tests in a private staged copy, saves original changed
files outside Dropbox, and atomically replaces each changed file. Repeat installs
accept exact upgraded bytes. The stage uses the actual local Python dependencies.
