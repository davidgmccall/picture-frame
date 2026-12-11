# Host-local Node dependencies

External deployments now install dependencies with npm ci using the locked
manifest and lockfile. Installations are staged privately, use production-only
packages with lifecycle scripts disabled, and validate Express resolution and
version before publication. The marker records both manifest hashes and Node
version/platform/architecture/module ABI. No-op apply and dry runs do not invoke
npm. The first install or a changed fingerprint may need network access.
Repository-direct deployments are unchanged.

The legacy node_modules symlink migrates to a real directory. Unknown real
directories and independently changed managed trees are refused. A failed npm
installation leaves live bytes untouched. Dependency tree snapshots participate
in the existing recovery journal and rollback, including interruption between
removing the old tree and publishing its replacement. The old symlink target
is never removed. Individual directory transitions and multi-entry transactions
are not globally atomic, and power-loss durability is not established.

Tests use a disposable local npm tarball fixture rather than downloading from
an external registry. This tests actual npm ci execution and package resolution,
not the full Express dependency graph. Existing JS tests remain separate. The
standalone helper coverage gate includes dependency failure/recovery paths.

Current limitations: entire dependency trees are hashed during validation and
copied into changed-deployment backups, even for asset-only changes. Backup
retention and performance are follow-up work. On a dependency installation
failure the prior deployment is preserved but normal startup stops; inspect the
error and rerun apply. No automatic service restart is performed by the helper.
