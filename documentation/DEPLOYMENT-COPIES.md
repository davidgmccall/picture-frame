# Deployment increment — content-based runtime copies

## Rationale

Automatic deployment now occurs before Node startup from Python, including
internal application restarts. Runtime web assets therefore no longer need to
be symlinked to the synchronized source checkout. Copying assets isolates the
running webserver from immediate source edits, and enables rollback of previous
file contents rather than only previous link targets.

## Implementation

- Retain the shell entry point, its existing options and the shared flock.
- Use a standalone Python implementation for SHA-256 ownership tracking,
  content comparison, atomic per-file publication, snapshots and recovery.
- Automatically migrate fixed managed symlink positions to regular files and
  real asset directories. Retain the single `node_modules` link in this phase.
- Keep persistent manifests and transaction backups in the local state directory.
- Journal before mutation, validate both generations, refuse unknown content,
  and resume or roll back mixed before/after states after interruption.
- Leave the Python startup policy, argument forwarding, normal application
  restart path, generated data, and unrelated top-level files unchanged.

## Verification

The deployment shell regression suite passed in two disposable sections (core
copy transaction and Python startup integration) using Node 22.16.0 and Python
3.13.5. Core tests cover legacy link migration, regular-file isolation from
source edits, asset addition/removal, no-op backup count, manifest conflicts,
byte-for-byte rollback after further source edits, invalid source refusal,
content conflicts, dependency resolution from the copied server, and lock
contention. Injected SIGKILL tests cover directory migration and regular-file
update interruptions, subsequent rollback/reapplication, and staging cleanup.
Injected late file creation is refused without overwriting the external writer.
The startup section covers direct execution, repository-local exclusion,
external destinations and aliases, host configuration expansion, process
replacement, bypass, missing-link/file repair and failed-deployment protection.
The 17 webserver unit tests and five bytecode-isolation unit tests also passed.

The original full application Python/JavaScript coverage gate has not been
rerun in this environment. The standalone copy helper is integration-tested;
its full branch coverage has not yet been established. No actual Raspberry Pi
or production directory has been modified or tested here. A minimal Express
fixture is used for the deployment suite, not a full npm installation.

## Boundaries and follow-up

See `DEPLOY-WEBSERVER.md` for detailed operation, backup format and migration
policy. The directory migration has a brief remove/create interval; file
publication is atomic per file, not a whole deployment transaction. SIGKILL
recovery is not proof of durability across power failure. Noncooperating
filesystem writers retain a narrow race around replacement/removal of an
existing entry. The manifest protects ownership, not malicious same-user edits.
Backup retention, standalone helper coverage, host-local dependency installation,
and asset-only source watch integration remain follow-up work.
