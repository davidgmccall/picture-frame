# Semgrep review for Picture Frame v2.0.0

Reviewed the [GitLab SAST report for `1fa4313`](https://gitlab.com/davidgmccall-group/picture-frame/-/jobs/18695786739/artifacts/file/gl-sast-report.json) against the source and compared the flagged lines with `v1.0.3`. The scanner job succeeded and reported 34 findings: 5 high, 11 medium and 18 informational. This review covers those findings and their input sources.

| Count and severity | Finding | Disposition |
| --- | --- | --- |
| 1 high | Process execution in `picture-frame.py:740` | Existing restart code replaces the process with the current Python interpreter and application path. It passes the original arguments as a vector and does not build a shell command. This is expected restart behavior. |
| 3 high | SQL construction in `benchmarks/benchmark_indexes.py:34,42,45` | Existing benchmark queries use fixed SQL clauses, bound values and a temporary synthetic catalog. There is no external SQL input on these paths. |
| 1 high | Request helper in `webserver/frame.js:12` | Existing browser-side fetch uses relative application routes. Selection values are URL-encoded as query parameters. The helper cannot initiate a server-side fetch. |
| 1 medium | Queue access in `picture-frame.py:1080` | Existing internal GUI callback queue uses a nonblocking read and processes at most 32 callbacks per dispatch. This bounds per-dispatch work. Overall queue pressure remains an operational consideration. |
| 4 medium | Credential file operations in `webserver/server-config.js:15–20` | New operations use an administrator-configured absolute path. The loader checks the resolved location against served roots, opens with no-follow and nonblocking flags, and checks file type, ownership, permissions, link count and size before accepting the credential. Keep the file and its parent directories under trusted local control. |
| 3 medium | Log append, enumeration and removal in `webserver/rolling-log.js:22,35,38` | Existing operations use configured local log paths. Cleanup is scoped to the configured directory and matching regular entries. Use a trusted directory to prevent local interference with log writes and retention. |
| 1 medium | Selection route regex in `webserver/frameweb.js:139` | The regex is built from one of two fixed route names and a fixed query key. Request data is the subject only and is limited to 4,096 characters before matching. |
| 1 medium | Log filename regex in `webserver/rolling-log.js:16` | Existing matcher escapes configured literals and uses a fixed-width date pattern. |
| 1 medium | Host allowlist regex in `webserver/server-config.js:66` | The rule flags the validator applied to administrator-supplied allowlist configuration at startup. Its alternatives distinguish bracketed IP literals from hostnames and the optional port has a fixed upper bound. |
| 18 informational | Benchmark assertions in `benchmark_image_loading.py`, `benchmark_indexes.py`, `benchmark_rgba_memory.py` and `benchmark_rgba_resize.py` | Assertions check benchmark invariants. Run these benchmarks without Python optimization to retain the checks. Application access controls do not rely on them. |

No scanner rules or coverage gates were changed. Keep the web listener, log paths
and credential file within the boundaries described in the [web access
guide](WEB-ACCESS-SECURITY.md) and [deployment guide](DEPLOY-WEBSERVER.md).
