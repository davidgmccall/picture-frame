# Phase 32b — Duplicate image export implementation

Consolidated the PNG save operation in save_web_picture into one path for
original and resized images. Preserved thumbnail dimensions, PNG arguments,
return values, and temporary image cleanup. Borrowed source images remain
open even when saving fails. Added a regression test for unresized save
failures with thumbnails enabled and disabled.

Retained public Display callbacks and database navigation methods: their
separate names and differing behavior are useful to callers. No web changes.
