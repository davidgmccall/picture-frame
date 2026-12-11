# DATE-DIM-1 — Photo date badge brightness

Based on DB8d.4c.4c. Production WAL activation remains deferred; no SQLite,
scanner, synchronization or private INI changes are included.

The per-photo date badge now retains the brightness factor used to prepare its
image. Both contrasting foreground and shadow are dimmed. Contrast selection
accounts for the already-dimmed image. Collage slots retain their own factors.
Daytime and unspecified brightness preserve the existing colors; factors above
1 do not brighten the badge. Recreated badges reapply the correct colors.
The separate right-hand information panel and undimmed web export are unchanged.
As with the photo itself, a changed brightness applies when a new photo is
prepared, not by recoloring an already prepared photo independently.

Run the consolidated install-and-verify script on clevo first. Confirm visually
with daytime, evening and night photo settings, including a collage and an
anniversary badge. No live display check was possible in the build container.
