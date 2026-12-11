# DB7c.1e.1 — Explicit recipient configuration and durable registry

This phase adds dormant settings and registry APIs; no application or scanner
calls them yet. Existing legacy synchronization is unchanged. Do not enable
SYNC_ENABLED in production until the controlled activation phase.

Both example INIs gain the same optional keys. Old INIs need no edits. Use the
same explicit roster in both private INIs at eventual cutover. Each pair is a
hostname and the actual local FRAME_DB basename on that machine. Include the
local hostname and every intended recipient, even if its machine is powered off.
For example (illustrative names only, not verified production settings):

```ini
SYNC_ENABLED = False
SYNC_HOSTS = [["raspad", "frame.db"], ["raspad5", "frame.db"], ["framepi5", "frame.db"]]
SYNC_TRANSFER_DIR = None
SYNC_RETRY_SECONDS = 30
SYNC_BATCH_SIZE = 32
```

Before activation choose an absolute shared transport directory on each host's
rclone mount, verify the mount itself, and use the real catalog basenames. Never
use a local fallback directory if the mount disappears. The parser intentionally
does not require the directory to exist, since availability is not membership.
It does not create directories or read remote files.

`load_settings(section, hostname=..., catalog=...)` validates typed or plain INI
values and returns an immutable settings object. `reconcile(connection, settings)`
explicitly registers configured recipients in the local catalog in a single
transaction, validates the catalog basename and persisted local identity, and
returns the complete fan-out mapping for `sync_ordering.queue_edit`. The caller
must use a local file-backed catalog and bounded SQLite timeout. `recipients`
reads that registered roster. Missing configured entries are retained rather
than retired; no TTL or transport discovery is used. Changing an existing route
fails atomically; permanent retirement and catalog renaming require a separate
administrative migration. Reconcile the roster before using it.

The new tables `sync_registry_identity` and `sync_host_registry` are created
only by explicit reconciliation with enabled settings, not by installation.
The registry shares the catalog's backup/restore lifecycle; restoring an older
catalog or another host's snapshot needs reconciliation and history protection
before activation. A registry is not a live availability check or authentication
mechanism. The application and scanner still use their previous configuration
and synchronization code. Worker scheduling, mount verification, history
protection, migration, and actual Dropbox delivery remain future integration.

Tests use disposable local catalogs and nonexistent transport paths. No live
catalog, rclone mount, or Pushover service is used.
