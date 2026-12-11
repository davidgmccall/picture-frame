# Information pane sizing

`File → Toggle Time` continues to control the right-hand clock, date, sunrise/sunset, indoor/outdoor temperature and forecast pane. The previous width was measured from placeholder date text using a different font, and restoring the pane reset the minimum width to 200 pixels regardless of the configured value. Longer labels could be clipped.

The pane now uses Tk's requested width for the entire nested frame (including icons, fonts, padding and borders). `INFO_PANE_WIDTH` is a minimum in pixels, with a default of 200 when `None`. Both startup and restoring a hidden pane use this minimum. The pane grows when longer content requires more space, but does not shrink when content becomes shorter during the session, avoiding repeated sash movement. The photo pane absorbs remaining width. The native Tk pane hide option removes the hidden pane and its sash from the layout. The INI file is not modified by the toggle.

During painting, the width check uses the settled geometry requests from the preceding paint; it does not force an extra idle update on every animation frame. Restoring a hidden pane explicitly settles pending geometry first. The initial configured width and runtime growth are reset on restart. No font sizes or collage controls are changed.

This corrects horizontal clipping where the available window width can accommodate the requested panel. On a sufficiently small or highly scaled display, the existing fixed font sizes, icons and vertical spacing may still exceed the available height; automatic font scaling and forecast wrapping are not part of this change. A very long label can also require more width than the screen can provide.

## Verification

- 137 display tests passed.
- Full Python run: 474 discovered, 453 passed, 4 optional skips, and the same 17 source-monitor failures reproduced with the preceding baseline and the same local dependency copy. The installed release wheel was unavailable in the test environment; the full application coverage gate remains to be verified on the target host.
- `picture-frame.py`: 1,478 statements, 386 branches, all covered under the local coverage configuration.
- Real Tk under Xvfb, 1920 × 1080: startup hidden/visible, show/hide, configured minimum, longer date and weather strings, and no shrink on shorter labels, at scaling 1.333, 1.75, and 2.0. Horizontal geometry passed all six cases. At scaling 2.0 the requested panel height exceeded available height, as noted above.
- No webserver or CI files changed.
