# Deployment backup retention and dependency snapshot optimization

## Scope

The deployment helper keeps persistent ownership and pending-transaction state
on the host. Successful changed deployments now retain the five most recent
valid snapshots for their destination. The just-committed backup has priority
if the wall clock has moved backwards. A read-only inventory and explicit
prune operation are available through the existing shell interface.

## Operations

```bash
bash deploy-webserver.bash --dest "$HOME/PicturesWeb" --list-backups
bash deploy-webserver.bash --dest "$HOME/PicturesWeb" --prune 5
```

`--list-backups` reports the logical byte size of recognized snapshots for the
chosen destination, newest first; it does not validate every stored blob.
`--prune KEEP` requires a positive integer and holds the normal deployment
lock. Pruning is refused during an interrupted transaction for that destination.
Unknown, incomplete, damaged, other-destination and extra-content backups,
legacy link backups and snapshots with residual staging directories are not
removed. These protections can result in more than five retained directories.
Automatic pruning is attempted after a changed deployment commits; errors are
reported as warnings and do not prevent starting the already-deployed server.
No-op deployments, dry runs and rollbacks do not automatically prune.

Pruning permanently deletes old snapshots. Save any historical backup you want
to retain outside the managed state directory before applying another change.
A retained backup is not necessarily immediately usable: rollback still checks
the destination's manifest and current bytes. Inventory sizes are logical bytes,
not filesystem allocation figures.

## Version 2 snapshot format

Before/after ownership maps are still complete. When the dependency tree is
identical on both sides of a transaction, the tree hash is recorded but the
actual dependency directory is not copied into the backup. Asset-only rollback
and interrupted recovery require that the existing dependency tree still match
that hash. Missing or altered unchanged dependencies cause a safe refusal.
Changed dependency trees retain complete before/after copies as applicable.
Version 1 backups remain readable by the new helper. An older helper cannot
read version 2 snapshots; keep the new helper when rolling back deployed files.

This reduces backup space and copy work for normal asset-only updates; it does
not remove the startup dependency-tree fingerprint checks or reduce copies of
changed dependency trees. Startup timing and Raspberry Pi SD-card performance
remain separate work. There is no new power-loss durability guarantee.

## Tests

The standalone gate adds coverage for asset-only tree omission, version 1
compatibility, damaged/missing dependencies refusing rollback, retention,
inventory, pending transaction protection, unexpected backup data protection,
damaged newest snapshots, and clock regression. The shell suite additionally
checks the new CLI operations, lock contention, pending refusal, and actual
snapshot counts with offline npm fixtures. The existing application and
JavaScript coverage gates remain unchanged.
