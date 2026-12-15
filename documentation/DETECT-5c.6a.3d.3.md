# DETECT-5c.6a.3d.3 — reviewed transactional relocation

Clevo only; legacy catalog only. The module consumes the private version-1 organizer receipt and verifies source absence, destination SHA-256 and size, catalog ID/path and storage mappings. A destination already indexed (including an alias) or an ambiguous text-keep override is a conflict, not permission to merge. Synchronized catalogs and unexpected schemas are rejected. No files are moved or deleted.

Preview a single receipt from the repository with:

```
~/.local/python3/bin/python3 -B -m pictureframe.relocation_reconcile /absolute/receipt.json /absolute/new-preview-directory
```

After reviewing the report, repeat with a fresh output directory and `--apply` to authorize the transaction. The tool revalidates all evidence, locks the scanner/restore and detection operations, and verifies a complete SQLite backup before writing. The original ID, all manual metadata, history and people associations are preserved. The exact path-based text keep is relocated atomically. Cache values are retained, but only matching source stamps and valid face keys/bounds are rebound to the destination stamp; stale keys are invalidated. An intent and result report and backup are retained. Reapplying a consumed receipt is rejected without a second mutation. No automatic recovery, duplicate merging, Pi identity transfer or organizer/scanner locking change is included. The installer never applies a production receipt.
