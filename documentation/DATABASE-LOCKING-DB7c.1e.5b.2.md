# DB7c.1e.5b.2 — read-only orientation evidence

No approval, migration, activation, deletion, journal-mode change, scanner run,
Pushover or production DB access. On raspad, the investigator revalidates the
preserved three-host review, reads the original inventory and checks the saved
local and pending-import snapshot hashes on each host. It reads the current
photos named by rotation conflicts and missing catalog paths, using LOCAL_DIR
from both private INIs (must agree). No photo bytes are sent over SSH, only
private path requests and EXIF/dimensions/byte hashes/status evidence. The remote
agent is supplied via stdin; no remote code installation. clevo is not contacted.

Existing display semantics checked against GitHub pictureframe/image_processing.py
(blob a6834f43e9b04b2a35aba3f3e2ad3c080909d625): rotation 0 and mirror NULL
uses EXIF; other values override EXIF, mirror first, counterclockwise rotation.
Compare actual transforms only when all three files are identical and valid
EXIF is present. Missing/invalid tags are explicitly inconclusive. Current file
bytes cannot prove historic EXIF or whether an edit was manual; neither EXIF nor
majority alone proves visual correctness. No proposals are approved. The 22
missing catalog paths may be missing files or unscanned files; report presence,
not insertions. Path aliases with two different files are ambiguous. File hashes
require reading each requested photo; no decoded image pixels are transferred.

Run from raspad: bash install-and-verify.bash ~/bin/all/picture-frame --investigate
The default preserved review and inventory paths match the December 8 captures.
An optional third argument changes the review directory, but remote inventory
locations remain pinned to the original capture. Output is a new private directory
under Downloads; only aggregated counts go to chatgpt.log. Preserve all original
snapshots. A failed investigation retains partial evidence, without a completed
summary. Keep SYNC_ENABLED=False; no restart required. A final quiescent inventory
and explicit baseline decision remain necessary before migration.
