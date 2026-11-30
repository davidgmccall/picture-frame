# Phase 14c — Offline Pushover integration regression

Run from the picture-frame checkout:

```bash
PUSHOVER_TEST_SOURCE="$HOME/bin/all/pushover/pushover.py" python3 -m unittest discover -s tests -p test_pushover_integration.py -v
PUSHOVER_TEST_SOURCE="$HOME/bin/all/pushover/pushover.py" ./picture-frame_test.bash
```

The four optional tests load the actual backend source with synthetic credentials, isolated HOME and XDG state, mocked logging and HTTPS, and socket/DNS guards. They verify duplicate suppression past the exit threshold, network failure and retry, disabled notifications, and corrupt metadata isolation. Without the explicit source path they skip, preserving standalone CI. No backend code is bundled. Use a trusted v1.0.0 checkout.

Validation: reconstructed Phase 14b and Pushover Phase 13 archives; 372 tests passed, 3184 statements and 868 branches fully covered. No live API calls in integration tests. JavaScript, physical display, and hosted CI not rerun.
