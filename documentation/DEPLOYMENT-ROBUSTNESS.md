# Deployment robustness — concurrency and interruption audit

## Finding and change

Previously an apply acquired the host-local lock only after computing the plan, and a no-op apply returned before acquiring it. A cooperating deployment could therefore be in progress while a no-op apply reported success. All apply operations now acquire the same exclusive nonblocking lock as rollback before reading destination link state. Source validation still precedes locking. Dry runs remain read-only advisory snapshots, not a guarantee of future state. The lock file is opened in append mode rather than truncated.

## Regression verification

The disposable shell test holds the lock while attempting a no-op apply and rollback; both must fail, while dry run remains usable. After release, an unchanged apply succeeds without a new backup. A fixture `ln` wrapper sends SIGKILL to the disposable deployment helper immediately after its first live link replacement. The test verifies a partial deployment, a completed before/after backup, successful rollback, preservation of generated and unrelated files, and recovery by reapplication after a second interruption. The existing Python deployment probe, actual process replacement, configuration selection and rollback checks still pass.

Tested on Linux with Node 22.16.0, using a disposable Express metadata fixture. No production deployment was changed. No Python or JavaScript production code was modified. Run the complete local regression and coverage gate to confirm integration.

## Limits and follow-up

The lock serializes cooperating operations sharing the same HOME/cache on one host. It is not a cross-user or cross-host lock, nor a lock on the running webserver. The helper still uses GNU `ln -sfnT` and checks link state before each mutation; individual replacement atomicity across supported versions, races with non-cooperating writers, and filesystem crash durability have not been established. A SIGKILL test is not a power-loss test: the backup is written before mutation but no explicit fsync durability protocol exists. Reapplying repairs the remaining links; rollback using the original interrupted operation's backup restores its original state if no conflicting changes have occurred. The audit does not implement backup pruning or automatic rollback. These are separate follow-up decisions.
