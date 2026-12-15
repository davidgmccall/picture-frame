# DETECT-5c.6a.3d.1 — Relocation evidence

The new `pictureframe.relocation_receipt` command records SHA-256, byte count,
source catalog identity and explicit destination before a CameraUploads move.
It verifies the destination contents after the source disappears. It does not
perform the move, authorize deletion, or edit any catalog. Exact content
matches do not by themselves resolve conflicting destination metadata.

This first increment is for clevo's verified Dropbox directory mapping only.
The organizer must supply the actual source/destination pair before moving a
file. Both CameraUploads spellings are supported; destination must be under
`all/`. A single catalog row must identify the source, and the destination
must be absent from both disk and catalog at preparation. Unindexed uploads
need no metadata relocation and are not accepted by this utility.

From the repository root, with a private receipt directory outside Dropbox:

```bash
mkdir -p -m 700 ~/.local/state/picture-frame/relocation-receipts
# Replace SOURCE and DESTINATION with the organizer's actual relative paths.
~/.local/python3/bin/python3 -B -m pictureframe.relocation_receipt prepare \
  "$SOURCE" "$DESTINATION" ~/.local/state/picture-frame/relocation-receipts/unique.json
# Organizer performs the existing move here.
~/.local/python3/bin/python3 -B -m pictureframe.relocation_receipt verify \
  ~/.local/state/picture-frame/relocation-receipts/unique.json
```

A failed preparation/verification is not proof that a photo was deleted.
The receipt is not an authenticated server statement; no metadata writes are
authorized, including on synchronized catalogs. A later integration must
revalidate evidence under the catalog locks and handle any destination row.
No existing cron, GUI, scanner, notification or organizer changes in this step.
Historical missing files lacking pre-move evidence cannot be proven by this
utility. Organizer source is required before integrating it.
