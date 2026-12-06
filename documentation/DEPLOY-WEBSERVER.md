# Deploying the picture-frame webserver

The repository is the authoritative source for the external runtime directory.
`deploy-webserver.bash` delegates file deployment to the adjacent
`deploy-webserver.py`. Bash, GNU coreutils, flock, Python 3.8+ and Node.js are
required. npm is required for the first host-local dependency installation and
when dependency inputs change. There is no Git pull or service restart during
deployment. Repository-direct web directories and JavaScript tests still use
`(cd webserver && npm ci)` in the repository.

## Automatic startup deployment

The Python application reads the effective hostname-specific `WEB_DIR`.
A nonempty directory resolving outside the repository is validated and deployed
before starting Node, including direct Python launches, private or public
launchers, and exec-based application restarts. The destination must already
exist. Empty paths and paths resolving inside the repository are left alone;
overlapping source and destination trees are refused. Symlink aliases to
external directories are resolved by the application. The Node child receives
the current absolute `WEB_DIR` explicitly.

Do not add a separate unconditional deployment call to personal launchers.
There is no change required for launchers that already execute `picture-frame.py`
and forward its arguments. `--no-deploy` skips deployment and is retained during
internal restarts. Help invocations do not deploy or start Node. A failed
managed deployment stops application startup.

## Manual preview and apply

Run from any directory, on the host owning the external runtime directory:

```bash
bash ~/bin/all/picture-frame/deploy-webserver.bash --dest "$HOME/PicturesWeb" --dry-run
bash ~/bin/all/picture-frame/deploy-webserver.bash --dest "$HOME/PicturesWeb" --apply
```

Use the actual configured directory, not necessarily `PicturesWeb`. The default
is `~/FramePhotosWeb`; the default source is `webserver` beside the real script
path. `--source DIR` overrides it for a separate source tree. No options means
read-only dry run. A dry run is an advisory snapshot and does not hold the
mutation lock. `Changes: 0` means no runtime files need to change.

## Managed assets and migration

- `frameweb.js`, `frame.js`, `frame.html`, `frame.css`, `rolling-log.js`,
  `server-config.js`, `package.json`, `package-lock.json`, and `index.html`
  (a copy of `frame.html`) become regular files.
- `icons/` and `favicon/` become real directories containing copied regular
  assets, including nested files. Only lowercase `.png`, `.svg`, `.ico`,
  `.gif`, `.jpg`, `.jpeg`, `.webp`, `.avif`, `.bmp`, `.json` and `.xml` are
  included. Hidden entries, generated/development directories and empty
  nested trees are excluded. Previously owned obsolete or now-excluded files
  (including `favicon.xcf`) are removed only if their current bytes match the
  ownership manifest. Source asset symlinks and special files in scanned trees
  are refused. Unknown or modified files inside these managed trees are refused
  and preserved, rather than silently overwritten or recursively deleted.
- `node_modules` becomes a real host-local directory. The helper stages
  `npm ci --omit=dev --ignore-scripts --no-audit --no-fund` using the source
  package manifest and lockfile. Its marker records both file digests and
  the Node version, platform, architecture and module ABI. A changed marker
  or missing tree requires installation; a current tree does not invoke npm.
  Dry runs never invoke npm. Unknown real dependency directories and modified
  managed trees are refused rather than silently overwritten. Existing legacy
  symlinks are replaced without touching their targets.
- Existing symlinks at the fixed managed top-level names are migrated, including
  `icons`, `favicon`, and `index.html`. Obsolete `frontdoor.js`, `kitchen.js` and
  `loft-basement.js` symlinks are removed; unrelated real files with those names
  are refused. The original targets of replaced or removed symlinks are untouched.
- Generated pictures, runtime logs, and all other top-level files remain
  outside the deployment scope.

A SHA-256 content manifest identifies previously deployed files. On later
startups, only missing or changed managed entries are written. A preexisting
regular file with exactly the desired bytes can be adopted without replacing it;
unknown differing files or independently edited managed files cause a refusal.
Inspect such a conflict before removing, relocating, or restoring the file.
Do not delete a manifest just to bypass ownership checks.

The helper validates required source assets, Node syntax, the installed Express
entry resolution and version inside the host-local dependency directory against
the source manifest/lockfile, and the server configuration parser using an
explicit absolute destination. Dependency installation and validation happen
before any live deployment changes. A failed npm install leaves the existing
files, manifest and dependencies intact, but automatic startup fails safely.
First installation or changed dependency inputs may need network access. Source
content fingerprints are checked again after validation and backup preparation.
A dependency version check is not a full npm dependency integrity audit.

The unchanged path still hashes every managed dependency file and validates
all four JavaScript files using native `node --check`. Node identity and
configuration validation share one subprocess; file modes come from the same
open descriptor used to hash file contents. The duplicated `frame.html` /
`index.html` source and package manifest/lockfile hashes are reused within a
validated snapshot, not cached across restarts. Existing fingerprints and
backup formats are unchanged.

Benchmark an already-current deployment without applying changes:

```bash
python3 -m benchmarks.benchmark_deployment --dest "$HOME/PicturesWeb" --runs 7
```

Use the configured directory on each host. The benchmark discards a warmup,
reports median/minimum/maximum elapsed times, and refuses to report a timing
if any dry run fails or proposes changes. It measures the helper, not overall
GUI startup. Do not compare timings from different hosts or different asset
sets as if they were the same workload.

## Persistent ownership state, backups and rollback

The manifest, transaction journal and backups are stored on the local host in
`~/.local/state/picture-frame/` (not in the served directory or disposable
bytecode cache). Keep this state and its backups. The shared nonblocking lock
remains at `~/.cache/picture-frame/deploy-webserver.lock`; do not delete it while
a deployment is running.

Before writing any live assets, apply saves a private `web-files.*` snapshot of
the before/after managed entries and immutable file bytes. Version 2 snapshots
copy dependency trees only when they change; unchanged trees must still match
the recorded fingerprint during rollback and recovery. Version 1 snapshots
remain readable. Trees are fingerprinted including file contents, modes and
relative symlinks; absolute or escaping dependency links are refused.
Dependency-changing backups can still consume substantial disk space. The console prints
a rollback command containing the destination and backup path. For example:

```bash
bash ~/bin/all/picture-frame/deploy-webserver.bash \
    --dest "$HOME/PicturesWeb" \
    --rollback "$HOME/.local/state/picture-frame/web-files.EXAMPLE"
```

Rollback checks the destination, manifest and backup content integrity, and
refuses unexpected intervening changes. It restores prior regular-file bytes
independently of subsequent repository edits. The migration backup can restore
the original symlinks and remove the newly deployed copies. Restored legacy
symlinks still refer to their original targets, not frozen copies of those
historical targets. Old `web-links.*` backups remain untouched but are not accepted
by the new copy rollback implementation; use the copy migration backup to undo
the migration. Successful changed deployments automatically prune older recognized backups,
keeping the five newest valid snapshots per destination by transaction metadata
modification time, with priority for the just-committed backup even if the clock
has moved backwards.
Unchanged deployments, dry runs and rollbacks do not prune. Use the maintenance
commands to inspect or explicitly prune existing backups (without source or npm):

```bash
bash deploy-webserver.bash --dest "$HOME/PicturesWeb" --list-backups
bash deploy-webserver.bash --dest "$HOME/PicturesWeb" --prune 5
```

Inventory is read-only and advisory; sizes are logical regular-file bytes, not
allocated disk blocks. Explicit pruning requires a positive keep count and the
same mutation lock as apply and rollback. Pruning is refused while a pending
transaction exists for the destination. Invalid/incomplete metadata, backups
with unexpected extra content, damaged older snapshots and leftover staging
directories are preserved, so the retained count can exceed five. Legacy
`web-links.*` backups and other destinations are untouched. If automatic pruning
fails after commit, a warning is emitted without blocking startup. Pruning is
permanent; preserve any historical backup you need outside the managed state
directory before running a changed deployment. Only the current or compatible
prior manifest can be rolled back; retention is not arbitrary version switching.

Regular-file replacement stages data on the destination filesystem and uses
atomic rename; creation uses a non-overwriting hard-link operation followed by
removal of its temporary name. Directory type transitions and the sequence of
multiple files are not atomic as a group. On a process interruption, the
persistent pending transaction lets the next apply resume its recorded operation
before planning new changes. Alternatively roll back the printed backup. A dry
run reports pending recovery without mutating anything. A conflicting external
write blocks recovery until the conflict is resolved. The lock serializes
cooperating deployments on this host, not unrelated filesystem writers. Actual
sudden power-loss durability has not been established. Do not manually edit
managed files or run an independent deployment while an update is in progress.

## Verification and operational boundaries

Run `bash tests/test_deploy_webserver.bash` for the disposable migration, update,
rollback, contention, interruption and Python startup integration tests. No live
Express application is started by these fixtures. The test runner and both CI
jobs already invoke this suite. The existing `--no-deploy` bypass, local
bytecode isolation and normal restart process are unchanged.

Changes to the repository no longer immediately alter the copied web assets.
The source watcher monitors its existing Python and top-level web sources
and recursively monitors allowlisted runtime assets in the bundled icons and
favicon directories using the same lowercase suffix policy. Changes, additions
and removals of runtime files participate in the existing settle/restart cycle.
Individual asset removals are valid; disappearance or replacement of a required
asset root detected through a file removal defers restart. JSON changes must
parse as objects; other assets are checked for readability, not rendered or
format-decoded. Development artwork changes are ignored. The external deployed
asset trees are not watched recursively: repository files are authoritative.
The monitor ignores symlinks and special files, so additions of these entries
alone may not trigger a restart; deployment still rejects unsafe source entries
when it runs.
An already-running Node process is not restarted by manual deployment. Perform
manual apply or rollback when a restart is acceptable, and restart normally
before relying on the deployed version. The external webserver no longer needs
the repository dependency tree. File copies do not make the Python application
itself independent of its repository.
