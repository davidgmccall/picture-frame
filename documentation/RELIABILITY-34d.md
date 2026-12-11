# Phase 34d — Image failure diagnostics and navigation state

Missing image paths now produce a warning. Failed manual navigation restores the previous current-image row and anniversary flag, keeping metadata consistent with the retained image for load/preparation failures. Existing slideshow retry and collage rollback behavior is unchanged. No files or database records are removed. Manual navigation does not skip over a bad row automatically; repeated navigation in the same direction may encounter it again. Automatic slideshow selection still updates the last-shown timestamp before decoding, as before.

Validation: 341 Python tests passed in 4.487 seconds; 3012 statements and 810 branches, zero missed. Headless tests only; no live GUI, hardware or HTTP validation.
