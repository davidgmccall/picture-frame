# Phase 15a.7 — Shell execution hardening

Replace both os.system calls with subprocess.run using argument tuples and absolute executable paths. Reboot and shutdown retain their original arguments and cleanup order; nonzero exit status is now reported by the existing exception handler. Renice retains best-effort handling of nonzero exit status and stderr suppression. Restart is unchanged. The Linux executable paths must exist on the deployment host; sudo permissions are unchanged. No shell is used.

Updated mocked lifecycle, worker, callback and startup tests verify argument lists and cleanup ordering. Full regression with the actual Pushover backend and simulated network: 373 tests passed, 3185 statements and 868 branches, 100% coverage. No real reboot, shutdown or renice was performed by these tests. Local Bandit verification is pending; subprocess usage may introduce low-severity B404/B603 findings, to be reviewed separately.
