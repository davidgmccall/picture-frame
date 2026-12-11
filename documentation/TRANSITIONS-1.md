# TRANSITIONS-1 — Additional scene wipes

Four effects join the automatic random selection for single-photo scenes with
an available outgoing source: downward wipe (22), upward wipe (23), horizontal
center-out reveal (24), and horizontal edges-in reveal (25). Existing IDs
0–21 and collage/no-outgoing fallback selection are unchanged. No new settings
are required. Both photographs remain stationary while the incoming opaque
scene (including its letterbox) is progressively copied onto a transparent
Tk overlay. The date-badge brightness changes from DATE-DIM-1 are unchanged.

The renderer copies only newly exposed pixel regions, with no per-frame image
resizing or blending. All pixels are copied exactly once, including odd widths
and heights. Frame counts are capped at 60, the reveal dimension, and (for
split wipes) the larger half-width. Scheduled duration is bounded at one
second, excluding rendering overhead. Resize, cancellation, completion and
exceptions follow the existing scene cleanup path.

Verification includes geometry and lifecycle tests, optional withdrawn-window
real Tk pixel/transparency checks (skipped when no display is available), and
the DATE-DIM-1 regression suite. No database, private INI, synchronization,
logging or hardware settings are changed. Visually verify on clevo first;
physical Raspberry Pi animation smoothness is not established by virtual Tk.
