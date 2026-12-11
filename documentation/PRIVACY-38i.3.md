# Phase 38i.3 — Remaining machine-specific references

Changed the fallback application log filename from `/tmp/frame-dropbox.log` to `/tmp/picture-frame.log` and updated the corresponding startup regression assertion. Configured log paths are unaffected.

A targeted text scan of application modules, tests, benchmarks, JavaScript, shared launch scripts, README and example INIs checked for known deployment identifiers and absolute home paths. The remaining obsolete configuration-key references in tests are intentional. Historical phase reports were not rewritten; review them individually before publication. Personal launch scripts and real INIs were excluded from the scan and remain unchanged. This is not a comprehensive secret or binary metadata audit.

Verification: `python -m coverage run -m unittest discover -s tests` passed all 364 tests in 4.649 seconds. `python -m coverage report -m` reported 3,167 statements and 864 branches, with zero misses or partial branches (100%). Live GUI and HTTP integration were not tested. No Git staging or commits were performed.

Next: prepare an explicit public source allowlist and review historical documentation separately.
