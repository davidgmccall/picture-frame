# DETECT-5c.6a.3a — Missing-file classification

Read-only diagnostic for clevo's legacy or synchronized catalog. Based on the
captured working-tree scanner (HEAD bbeff5779448134aa0c3e06531c575ced8975a8f).
No change to picturesDB5.py, GUI removal, synchronization schema, scanner,
cron, runtime release pointers, logging policy, or Pushover.

The audit opens a read-only SQLite transaction, checks catalog integrity and
records path/id/show plus whether any sync_* schema is present. It obtains fresh
file-only listings of Dropbox:Pictures and Dropbox:Camera Uploads via the
existing dgmpi@framepi5 SSH/rclone path. It recognizes the verified clevo
all/linux/mac/pi and CameraUploads/Camera Uploads top-level directory links.
It does not authorize deletion, even for remote-absent candidates. Same-name
remote matches elsewhere are only hints, not proof of moved identity. Case
variants, invalid paths, unsafe links, inaccessible storage and unmapped roots
are kept separate. Failed listings, empty Pictures inventory, ambiguous
case-insensitive names and changed storage mapping abort the report.

The two remote listings and local filesystem observations are not atomic.
Successful listing is not proof of permanent deletion; absence must be
reconfirmed before a later guarded write. No hashes or metadata identities
are inferred from filenames. No live photograph content is downloaded.
The report includes counts and each non-present row; raw remote listings
and report are retained in a private local verification directory.

The current scanner's legacy deletion and sync-history protections remain
unchanged. 6a.3b will require a separate explicitly verified write design;
6a.3c will handle scheduled integration. This increment is intentionally
manual and read-only.

Run the installed audit again using the user Python, with a new output
subdirectory of an existing private state directory:

    ~/.local/python3/bin/python3 -B ~/bin/all/picture-frame/pictureframe/missing_file_audit.py /path/to/private/new-audit

The install script runs tests and a live audit before installing only three
new files. Existing differing files cause failure instead of overwrite.
