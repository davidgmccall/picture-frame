# Phase 38i — Privacy audit

Publication is not yet recommended. Static inspection identified personal recipient labels and configuration keys in the main application, GUI menus, configuration loader and example INI; personal name normalization in the scanner; and a deployment-specific fallback log filename and corresponding test. Move these settings into private configuration with a migration path before publishing. Do not copy personal values into public examples or tests.

Historical phase reports require review before inclusion. The working snapshot contains older reports at root as well as newer reports under documentation/. Do not stage either group wholesale. Preserve the personal launcher and actual INIs locally.

A limited pattern scan of text source, examples, scripts and documentation found no matches for email addresses or selected credential signatures (AWS access key, GitHub token, Slack token, Twilio account SID, private key header). This is not a comprehensive secret scan; binary assets, metadata, Git history and actual private INIs were not audited for publication. No private values are reproduced here.

Additional ignore rules cover SQLite3 catalogs and sidecars, environment variants and key files. Ignore rules do not protect already tracked files. Use an explicit staging allowlist and inspect the staged diff before committing.

Regression: 360 tests passed in 5.039 seconds; 3143 statements and 848 branches, zero misses (100%). No production code changes. No Git staging or commits. Hosted CI and live GUI not tested.

Next: generalize recipient configuration and scanner normalization with backward-compatible private migration, then review the publication allowlist and clean checkout.
