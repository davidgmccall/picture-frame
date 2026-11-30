# Phase 16f — Picture-frame installed Pushover verification

Pushover 1.1.0.dev0 is installed as the editable distribution `dgm-pushover`. The existing picture-frame wrapper already imports `pushover` normally. No production changes are required. The offline probe imports the installed module and uses the real wrapper, synthetic credentials, simulated HTTPS, socket/DNS guards and temporary metadata. It requires isolated mode and confirms the expected editable module origin.

Temporarily disable `local-pushover.pth` before running the probe, with a backup and restoration on exit. The old file is shared by other applications, so leave permanent removal until Phase 16g. An editable module finder does not necessarily expose the adjacent private `pushover_secrets.py` module. Before disabling the legacy path permanently, configure `PUSHOVER_CONFIG_FILE` to an absolute, trusted existing private Python configuration file in the environment of both applications (including their personal launchers or services). Keep secrets outside the picture-frame repository. No production credentials need to be loaded for this verification. Restart applications after changing configuration.

Use the same interpreter that runs the frame. Phase 16e verified wheel and source installs; this phase checks the editable installation in the consumer context. This is not a live notification or hardware test. The Python runtime guards are not an OS sandbox.

The old source-based integration tests remain useful; run `PUSHOVER_TEST_SOURCE="$HOME/bin/all/pushover/pushover.py" ./picture-frame_test.bash` for full regression and manual startup (notifications disabled by that runner). These tests supplement the installed-module probe rather than replacing it.
