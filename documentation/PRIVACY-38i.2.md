# Phase 38i.2 — Configurable scanner name normalization

Personal regex substitutions are now loaded from private `picturesDB5.ini` as ordered `[pattern, replacement, ignore_case]` triples. The migrated private configuration preserves the original six substitutions and their order. The public default retains only generic ampersand whitespace normalization. An empty list disables normalization. Invalid rules are rejected before scanning. No existing catalog is modified by installation.

Python regression: 364 tests passed; 3,167 statements and 864 branches, none missed (100%). Actual XMP scanning and hosted CI were not exercised. The private configuration is based on the recovered snapshot; review local differences before replacing it. Keep private INIs and backups out of Git.
