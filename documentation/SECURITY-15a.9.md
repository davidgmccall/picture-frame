# Phase 15a.9 — Private fallback logs

Both missing-parent log fallbacks now use `pictureframe.log_paths.fallback_log_path`.
An absolute XDG_STATE_HOME is honored; otherwise ~/.local/state is used.
The picture-frame subdirectory is owner-only (0700), and the initial log is
owner-only (0600). Existing directory symlinks, non-owned directories,
file symlinks, nonregular files and multiply linked files are rejected.
Configured log paths are unchanged. Existing /tmp logs are not migrated.
The state directory ancestors must be trusted; this is not protection against
same-user interference. The existing rotating logger can recreate files with
umask-derived modes after clearing or rotation; the private directory protects
those files. Unsafe or inaccessible fallback storage raises an error rather
than reverting to shared temporary storage.

Regression: 380 tests passed, 3218 statements and 880 branches, 100% coverage,
including simulated Pushover integration. Bandit and hardware not verified.
