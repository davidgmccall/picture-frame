# DB7c.1e.5c.2 — legacy synchronization interlocks

Legacy import merge, connection backup, copy, GUI import/export, legacy metadata
edits, and async import publishers now acquire a host-local nonblocking shared
fence. A queued publisher reacquires the fence inside its worker. Once a future
migration driver has stopped the applications and scanner and acquired the
exclusive fence, it can persist a blocked marker. An in-flight cooperating
operation prevents acquiring the exclusive fence; no forced termination occurs.
A marker, even if empty or malformed, disables legacy transfers and rejects
legacy edit and copy calls. The lock file is never removed by this code.

State is private and local under `~/.local/state/picture-frame/legacy-sync/`.
The marker is not created by installation or normal operation. Verification uses
only temporary state and synthetic catalog/transfer fixtures. No activation CLI
is supplied. Keep SYNC_ENABLED=False until cutover is implemented and verified.

The fence covers cooperating code running under the same OS user on one host;
it is not a distributed lock and cannot stop old Python processes, unpatched
checkouts, external scripts or raw SQLite writers. Stop slideshow and scanner
processes and prevent restarts/cron before final re-inventory and migration.
The fence alone is not a transaction spanning a GUI edit and queued publication;
final metadata validation and preservation of legacy files are still required.
It does not yet prevent direct restore calls or scanner path mutations. Local
legacy copy is also fenced (including generic callers); safe synchronized
backup/export will be introduced before activation. No automatic unblock API.
The normal scanner and read-only GUI paths remain operational before cutover.
