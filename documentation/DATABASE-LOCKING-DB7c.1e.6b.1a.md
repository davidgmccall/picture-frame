# DB7c.1e.6b.1a — deterministic security test

The 6b.1 installer uses umask 077. Creating a directory with mode 0755 therefore produces mode 0700. The insecure-state test now creates a private directory, explicitly sets mode 0755 and confirms its mode before asserting rejection. The production interlock, activation coordinator and recovery evidence are unchanged. The installer verifies the old test hash before replacement, saves a backup, and requires the same 247 tests. No activation is performed if verification fails.
