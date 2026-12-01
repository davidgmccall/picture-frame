# Phase 16j.5a — Picture-frame shared source-monitor dependency

Baseline: `84959fb6057d48424376c321e7e5b6bc1499fef0`.

Add the independently published `dgm-source-monitor` v1.0.0 wheel to
`requirements.txt`, using the SHA-256 URL fragment from the audited release.
The wheel is identical to the artifact already verified on GitHub and GitLab
and installed for Holiday Display. Python 3.13 or newer is required by this
package; it has no runtime dependencies. Existing Picture-frame Python CI
jobs use 3.13 and already install the requirements file.

Both Python CI jobs now check the installed distribution version, absence of
runtime dependencies and public `SourceMonitor` import before coverage runs.
JavaScript jobs and existing security scans are unchanged. No application
Python source, launchers, configuration, or restart behavior changes in this
phase. Source monitoring will be integrated in subsequent increments.

For local testing, reuse the original audited wheel, with SHA-256
`e3cf19a5f3b2196e5cacc99b438bdcee3a8003b72b6dd08b6aa91bdebab30516`.
If already installed in the same interpreter, no reinstall is necessary.
Do not replace an intentional editable installation with a wheel unless
that is desired; the production requirements pin is for reproducible installs.

Validation: requirements parsed successfully, both updated YAML files parsed,
and their Python preflight command executed successfully in an isolated
Python 3.13.5 environment using a locally built test wheel from the verified
release source (not the published audited binary). The published artifact
itself was verified by the user in Phase 16j.3g.4c. Full Picture-frame tests
and hosted CI remain to be run against this increment.
