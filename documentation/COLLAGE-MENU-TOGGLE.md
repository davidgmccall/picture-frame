# Automatic collage menu toggle

The Animation menu now includes `Allow Collage: Yes/No`, immediately after
`Force Collage`. It updates the display instance's runtime setting, initialized
from `ALLOW_COLLAGE` in the host's INI. It does not write to the INI or modify the
module-level setting. Restarting restores the configured default.

Changing the setting neither pauses nor resumes animation, cancels the active
collage, nor resets the viewing interval. Disabling automatic selection prevents
new automatic collages; a partially assembled collage can finish normally.
Enabling selection restores the existing automatic selection policy (including
anniversary collages). `Force Collage` remains available regardless of the setting.
The existing `File → Toggle Time` command already toggles the right-hand clock
and weather pane, so it is unchanged.

## Verification

- The new tests cover runtime toggles, menu label updates, independence between
  display instances, startup defaults, unchanged animation state, completion of
  an active collage when automatic selection is disabled, and continued manual
  collage selection. Existing selection tests exercise the instance setting.
- The real Tk menu was also invoked in a virtual X display to verify indices,
  labels, toggling, and retention of the existing Force Collage command.
- In the local environment, 473 tests were discovered; 452 passed, four optional
  Pushover tests were skipped, and 17 source-monitor tests failed. All 17 failures
  were reproduced using the unchanged baseline and the same locally retrieved
  Source Monitor source (its zero-settle-time behavior differs from the behavior
  expected by these tests). The pinned installed wheel was unavailable here.
  The changed application modules have 100% statement and branch coverage in
  the local run, but the complete coverage gate must be confirmed on the host
  with the verified wheel. No source-monitor or coverage exclusions were added.
- No webserver code, INI files, dependencies, or CI workflows are changed.
