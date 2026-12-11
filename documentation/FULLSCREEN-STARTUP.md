# Fullscreen startup and restart

## Issue

On Raspberry Pis, occasional picture-frame restarts leave desktop panels and window decorations visible. The previous sequence requested both fullscreen and maximization before Display constructed widgets and requested a smaller explicit geometry. On X11, window-manager state requests are asynchronous, so that sequence can lead to competing geometry/state changes. This is a plausible cause, not a proven diagnosis of the Pi compositor.

## Change

- Withdraw the root immediately after creation, build widgets and menus, then request topmost/fullscreen and deiconify.
- Remove the competing `-zoomed` request. Keep the normal geometry as a pre-fullscreen fallback.
- Verify mapping and the Tk fullscreen attribute after 250 ms; if not confirmed, reissue fullscreen, check after another 750 ms, and if needed retry once more. A final check 1500 ms later logs `Fullscreen not confirmed by window manager; geometry=...` if unsuccessful. Timers are approximate and may be delayed by event-loop load.
- Skip callbacks once the display is stopping; report Tk callback errors. No blocking waits, forced focus, window-manager bypass, repeated application restart, or external runtime dependency. The normal quit/restart/menu controls are unchanged. No INI changes.
- The check uses the window manager's reported state, rather than comparing against the entire virtual desktop, which could be inappropriate on multi-monitor systems. It cannot guarantee that every compositor honors fullscreen or accurately reports its state.

## Verification

Five new headless tests cover immediate confirmation, delayed mapping, retries, bounded refusal, shutdown and Tcl error handling; the startup test checks the ordering of withdrawal, display construction, menu setup, fullscreen and the event loop. A disposable Xvfb/Openbox display was used for eight successive real Tk widget construction and fullscreen operations, alternating the initial information-pane state. All eight confirmed `_NET_WM_STATE_FULLSCREEN` and zero frame extents. The empty application menu reserves two pixels internally in this environment; no external decorations were present. Information pane toggling preserved fullscreen.

The Python application suite passed 479 tests (475 passed, four existing optional Pushover skips), with 100% statement and branch coverage under the isolated coverage configuration. Source Monitor was tested using the locally reconstructed v1.0.0 source matching the retrieved upstream source, not the hash-pinned wheel. JavaScript/deployment shell integration were not rerun in this GUI-only increment.

## Physical verification

Install after the information-pane sizing increment. Restart from the frame menu and the web interface several times on each Pi. Check that the desktop panel and title bar are hidden, the photo and information pane occupy the display, and Toggle Time and collage menus still work. If the problem recurs, check the picture-frame log for fullscreen warnings and record desktop session/window manager (X11 or Wayland). A real Pi desktop test remains required.
