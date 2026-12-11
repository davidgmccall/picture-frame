# Phase 38j.1 — Bundled solar icons

The project owner confirmed authorship of both original GIFs and approved bundling them. The original bytes are retained. The application resolves each solar icon from ICON_DIR first, then from assets/ relative to the application script. ICON_DIR remains the weather icon directory. No private configuration migration is needed.

Both GIFs are included in the publication manifest (141 entries). The regression test verifies both bundled GIFs and override precedence. Python coverage run: 365 tests passed; 3173 statements and 866 branches, none missed. Live GUI and hosted CI were not tested. Missing override files fall back to bundled files; missing or corrupt bundled files are still installation errors.
