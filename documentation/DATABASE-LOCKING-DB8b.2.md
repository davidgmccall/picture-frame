# DB8b.2 — Scanner transaction optimization

Prerequisite: DB8b.1 connection reuse.

The scanner used to commit INSERT OR IGNORE for every accepted photograph, even when the existing row and tags were unchanged. Tag reconciliation also committed each individual association change separately.

The scanner now compares the existing row and nonempty tag set with a read-only query. Unchanged rows (including an empty incoming tag list) bypass the write transaction. Changed or new rows are checked again after BEGIN IMMEDIATE. The photo insertion, tag removals, person insertion and association insertion commit as a unit, with no mutation of the input names list. Existing photo rotation, mirror, visibility, timestamps and other metadata are not overwritten. An empty tag list still preserves existing tags. Duplicate input names are normalized in original order.

Each new photo transaction uses at most eight attempts, caps each SQLite busy-handler wait at 250 ms (preserving lower timeouts), and sleeps 50 ms between retries after rollback. Non-lock errors propagate; no retry occurs when rollback fails to leave the connection idle. This bounds the number of retries, not every possible filesystem or SQL operation. The existing read policy and all other commit paths are unchanged. Image metadata extraction remains outside the transaction. The fast no-op check is a point-in-time observation; a later concurrent deletion or tag change will be considered at the next scan.

Legacy path resolution still runs before the photo transaction and can change rows; `_finish_scan`, deletion/history semantics, OCR and face scanning are not changed. DB8b.3 must review those paths, including history on missing/reappearing photos. This change does not switch journal modes or change synchronization protocol, configuration or worker behavior. It reduces write contention but cannot guarantee no future lock errors.

Verification uses isolated temporary SQLite catalogs and the real scanner definitions and prior connection helper. It covers unchanged rescans, atomic changes, rollback, independent writer recheck, bounded begin/commit contention, caller transaction ownership and timeout restoration. The install also runs the 310 earlier synchronization tests. No production scanner is invoked. After verification, commit picturesDB5.py and tests/test_scanner_transactions.py on the Git workstation. The phase notes follow the existing private documentation policy.
