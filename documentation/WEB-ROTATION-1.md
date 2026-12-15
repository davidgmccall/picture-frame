# WEB-ROTATION-1 — Browser preview refresh after manual orientation changes

The browser polls `/curHash` and reloads `curImage` only when `imageHash` changes. The legacy key contained the catalog angle but omitted `rotation_mirror`. With EXIF orientation 6 or 7, a manual rotation can keep the stored angle at zero while changing NULL (automatic EXIF) to 0 or 1 (explicit manual orientation). The physical display and `cur.png` can then be correct while the browser keeps an old image.

Retain the legacy tuple for automatic orientation and old rows. Append `;manual=0` or `;manual=1` for explicit manual orientation; the browser accepts both key formats and retains the angle and filename labels. The server remains unchanged because it forwards the key as a string. This does not alter the catalog, EXIF data, photo bytes, display brightness, command authorization, or publication of `cur.png`.

Regression tests cover SQLite rows, automatic/manual/mirrored identity, real display and neutral preview pixels at normal/dimmed brightness, and browser command/poll ordering, image reloads and labels. Restart the frame so the managed web deployment receives both source changes, then reload the browser and test clockwise, counterclockwise and 180-degree rotation. No version or release tag is changed in this increment.
