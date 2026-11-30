# Phase 15a.11 — Exception handling

Replace silent canvas cleanup failures with debug diagnostics and failed weather notification handling with a fixed warning. Keep broad ordinary-exception recovery at these best-effort boundaries; reboot remains in the finally block. No exception details or credentials are logged by the new messages.

Restrict write_flush recovery to OSError and ValueError (including closed streams); unexpected errors and process-control exceptions propagate. Return quietly on expected stream failures to avoid recursive logging through a failed output stream.

Regression: Python 3.13.5, 383 tests passed, 3219 statements and 880 branches, 100% coverage, 4.499 seconds. Pushover integration used simulated network requests. No live reboot or physical display test. Bandit unavailable locally; expected four B110 findings removed, no new suppressions. Earlier phase scan results still need confirmation.
