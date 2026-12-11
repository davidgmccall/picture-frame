# DB8d.4c.4b — Controlled WAL testing

Baseline: DB8d.4c.4a. This is a test-only increment. No application code,
configuration defaults, synchronization logging, or existing databases are
changed. No production conversion utility is supplied.

The regression test exercises explicit DELETE → WAL → DELETE conversion of
an application-created disposable catalog, verifying persisted journal mode,
metadata and integrity. A pinned SQLite reader, real scanner storage and GUI
read paths exercise visibility during scanner write transactions and after
commits. Existing crash, restore, backup, checkpoint and simulated four-host
mixed-mode synchronization regressions are retained.

## Installation and verification (clevo)

Install using the consolidated archive's install-and-verify.bash against the
verified DB8d.4c.4a repository. The installer checks prior and installed file
hashes and refuses unexpected pre-existing new files. No live catalog is used.

## Standalone filesystem probe (raspad)

Copy the same outer archive to raspad; extract it outside the repository.
Do not install the source increment there yet. Run:

    python3 wal-host-probe.py /actual/local/catalog/directory

Supply the existing directory that contains the active FRAME_DB, not the
file itself. Use its actual resolved local directory, rather than a generic
/tmp or a synchronized/remote mount. The example configuration uses
~/.local/share/picture-frame, but private configurations may differ.
The script requires Python 3, Linux findmnt and write permission in that
existing directory. It creates a randomly named private temporary directory
on that same filesystem and works exclusively on a new disposable database.
It rejects unsupported or ambiguous filesystem types before writing, checks
cross-process commit and rollback while a reader is pinned, verifies checkpoint
recovery, explicitly returns the disposable database to DELETE, checks data
integrity and removes its temporary directory. An interruption such as SIGKILL
may leave the uniquely named probe directory; do not delete catalog sidecars.

The probe is a local SQLite capability check, not live application testing or
proof that all workloads are safe. Four-host synchronization tests simulate
hosts on one machine. Actual raspad and other Raspberry Pi tests require their
own results. No production journal mode should be changed in this phase.
