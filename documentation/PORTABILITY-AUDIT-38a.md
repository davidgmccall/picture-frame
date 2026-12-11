# Phase 38a — Portability audit

## Scope and results

Reviewed the Python application, scanner, configuration loader, shell launchers and webserver configuration. No production changes were made. Regression run: 359 tests passed in 4.818 seconds; 3,143 statements and 848 branches, none missed (100%).

## Findings and proposed follow-up

| Location | Finding | Proposed phase |
| --- | --- | --- |
| picture-frame.bash | Fixed checkout and interpreter paths, architecture-specific Dropbox mount count, fixed icon and database readiness checks, unbounded waits, fixed log directory | 38b: portable launcher with explicit opt-in readiness checks; preserve existing deployment behavior where requested |
| picture-frame_test.bash | Opens coverage in desktop browser and launches GUI after automated tests | 38b/38f: separate headless CI invocation from interactive workflow |
| pictureframe/configuration.py | Adjacent INI and required hostname section; numeric validation is limited to selected options | 38c: review defaults and validation without breaking existing INIs |
| picture-frame.py | Person-specific messaging keys; fixed fallback log path; sunrise/sunset assets required | 38c/38g: generic optional recipients, configurable logs and documented assets |
| picturesDB5.py | Personal name normalization in scanner; fixed fallback log path | 38c: separate deployment-specific rules from generic normalization while preserving existing catalog behavior |
| requirements.txt | External system dependencies and pinned Git dependency | 38d: review reproducibility and optional dependencies |
| webserver/server-config.js | Environment-based paths already supported | Preserve current implementation |

## Safety and compatibility

Do not publish real INIs, credentials, private paths or photo metadata. Review tracked files and history before publication. Do not remove existing deployment-specific readiness checks without a migration path. Keep missing-file deletion safeguards intact. Do not silently change existing person normalization rules, since that could change catalog identity matching. README and LICENSE remain at repository root; phase reports belong in documentation/.

## Limitations

Static audit plus Python regression only. No live GUI, mount, hardware, HTTP integration or benchmark verification in this phase. No launcher or configuration changes yet. Findings are targeted, not an exhaustive security audit.
