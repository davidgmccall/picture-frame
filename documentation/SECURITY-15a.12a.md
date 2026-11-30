# Phase 15a.12a — Restore web server pipes

The Phase 15a.12 B603 annotation in `pictureframe/web_server.py` inadvertently commented out `stdin=PIPE` and `stdout=PIPE`. The real application consequently failed when calling `process.stdout.fileno()`. Restore both keyword arguments on a separate line. Remove stale explanatory text after the B603 annotation on the existing renice call; its executable arguments are unchanged.

The mocked startup test now checks the full Popen call, including all three pipe arguments. A new optional real-Node test uses a temporary directory and a small isolated JavaScript fixture to verify stdin, stdout, stderr, nonblocking reads, and child cleanup. It skips when Node is unavailable and never opens a network listener or starts the production web server.

Validation: Python 3.13.5, 385 tests passed (including the real Node fixture and simulated Pushover integration), 3,223 statements, 882 branches, no missing statements or partial branches, 100% coverage. Local Python 3.14 coverage counts may differ; the user's preceding run reported 3,216 statements. Bandit and the production GUI were not run in this environment.

Separately, the user’s Holiday_display log showed three unexpected picture-frame test modules. These match filenames in the Phase 15a.6 picture-frame archive, not the Holiday_display source tree. Review and quarantine only untracked, matching copies; do not delete or overwrite local work. Check whether any other Phase 15a.6 members were inadvertently installed in Holiday_display, including README.md. No Holiday_display production changes are included in this update.
