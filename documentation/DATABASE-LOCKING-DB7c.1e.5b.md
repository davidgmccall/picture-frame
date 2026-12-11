# DB7c.1e.5b — Preliminary reconciliation over SSH

Run from raspad; the coordinator reads the known preserved inventory.json files
from raspad, raspad5 and framepi5. SSH uses dgmpi, normal host-key checking,
and existing authentication (password prompts are allowed). Clevo is not
contacted. Remote commands only verify hostname, hash and read the inventory.
No live database, configuration, cron, or Dropbox file is changed. No remote
SQLite connection is made. This does not install software on the remote hosts.

The private output directory contains the three inventories, review.json,
decisions.json (all conflicts deliberately unresolved) and summary.json.
Only counts, import filenames and digests are printed, not photograph paths.
Keep the directory and the original preserved snapshots. The summary is not
proof of a final cutover fence; these preliminary inventories were gathered
at different times with legacy synchronization running. If imports differ,
stop and refresh inventories rather than select a cached copy arbitrarily.
The keep-text union is additive. Missing paths are reported, never inserted.
Do not infer recency from file times. No baseline is applied or activated here.
The eventual migration needs fresh quiescent inventories and explicit decisions.
