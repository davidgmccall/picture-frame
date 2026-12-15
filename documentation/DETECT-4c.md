# DETECT-4c — bounded full-catalog backfill

The verified DETECT-4b.3a refresh indexed all 49 previously unindexed clevo candidates. The detection driver now accepts 1–50,000 pending attempts per detector (default 100), enabling a single inventory pass per detector for the current collection. Large runs report detector progress every 100 attempts; catalog application reports progress every 100 checked pairs and its elapsed time. No fingerprint validation is removed.

The existing private checkpoint, detector recipes, per-photo transactional writes, directory boundaries, and scanner process lock remain unchanged. Interruption preserves completed detector records and committed catalog writes. A large run holds the scanner process lock for its duration: scheduled scanning may skip. The driver performs OCR, then faces, then applies matched pairs. Cached pairs are revalidated on resume. Missing or unreadable photos are deferred, not deleted.

Suggested first measurement: `nice -n 10 python3 -u bulk-detection.py --limit 1000 --apply`. After checking the result, the remaining backfill can use `--limit 23000 --apply` on clevo. This increment neither activates peer synchronization nor changes configuration, journal modes, cron, or the manual-edit protocol.
