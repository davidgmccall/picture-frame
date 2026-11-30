# Picture Frame changelog

## 1.0.2 (release candidate)

### Security and reliability
- Make Pushover notifications optional and isolate backend failures and duplicate-limit exits from the display and database processes. Configure database notification application selection outside source code.
- Replace shell-based power and priority commands with explicit subprocess arguments; resolve the Node executable and preserve all three communication pipes.
- Retain certificate verification for network requests, restrict weather requests to fixed HTTPS endpoints, reject redirects and validate icon identifiers.
- Use private user-specific fallback log storage rather than predictable shared temporary paths.
- Restrict dynamic SQL fragments to reviewed fixed clauses and generated placeholders; retain SQLite parameter binding.
- Improve exception diagnostics at canvas and notification boundaries and narrow output-stream error handling.
- Record targeted Bandit reviews and exact historical Gitleaks exclusions for revoked credentials and synthetic fixtures. Existing Git history is preserved.

### Tests
- Add offline Pushover integration, credential configuration, log safety, SQL parameter binding, HTTP validation and real isolated Node subprocess regression tests.
- Local verification: 385 Python tests and 21 JavaScript tests; 100% Python statement/branch and JavaScript line/branch/function coverage. No outstanding findings in the recorded normal security scans.

### Verification and release status

Recorded local verification on 2026-11-30 (Python 3.14.4): 385 Python tests passed, 3,216 statements and 882 branches covered (100%). The 21 JavaScript tests also passed with complete line, branch and function coverage. The audited shared Python environment had no known dependency vulnerabilities. The JavaScript dependency audit also passed. The normal Bandit scan had zero outstanding findings; the separate annotation review accounted for 14 findings and known scanner warnings. The recorded historical and current-source Gitleaks scans passed with reviewed fingerprint exclusions where applicable. These results describe the tested environment, not a guarantee of security or a new hosted CI run. Planned tag: `v1.0.2`. Final staged-file review, hosted CI and publication remain pending.
Manual production startup, browser and hardware verification remain to be confirmed.
