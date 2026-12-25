# Temporary dependency audit exception

Accepted 2026-12-25 for the picture-frame application CI lock only:

- Pillow 13.0.0, CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9).
- Advisory: https://github.com/advisories/GHSA-rr9w-vmjp-9cg9
- The advisory describes a process crash in signed integer ImageMath division/modulo. The qualification source is checked for direct references to that module before publishing this policy. This does not prove absence of indirect exposure or cover unrelated Pillow defects.
- The exception expires at the start of 2027-01-31 UTC, or stops applying sooner if the audit finding advertises a fixed version. Review and remove it after updating the locked Pillow version to a verified fixed release. Do not extend automatically.
- The raw audit report, vulnerability identifiers, and warning are retained. Only a complete report covering the exact locked application versions, with the single accepted finding and pip-audit exit status 1, may pass. Clean reports still require exit status 0. The auditor dependency lock has no exception. Other findings, skipped or missing reports, duplicate dependencies, and other exit statuses still fail CI.
- No runtime dependency, source-monitor pin, Pushover pin, release tag or production setting is changed by this policy.

When a fix is available, remove the exception and its dedicated tests, regenerate and review the locks using the normal CI lock generation procedure, and rerun both repository pipelines. A clean audit alone does not authorize deployment.
