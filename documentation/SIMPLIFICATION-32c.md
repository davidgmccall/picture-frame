# Phase 32c — Comment cleanup

Reconstructed the Phase 32b baseline from the full Phase 31h archive and the 32a/32b deltas.

- Removed abandoned stdout redirection, psutil network diagnostics and child-process termination examples from `unbuflogger/logger.py`.
- Removed the inaccurate PNG conversion comment (the output is JPEG) and clarified weather icon caching and reboot comments in `picture-frame.py`.
- Corrected the timestamp fallback comment in `picturesDB5.py` to describe modification time, not creation time.
- Clarified the subclass override comment in `tkdialogs/dialogs.py`.

No executable code changed. Active logging, CLI output, lint directives and useful implementation comments were retained.

Validation: `python -m coverage run -m unittest discover -s tests` passed all 326 tests. `python -m coverage report -m` reported 2,944 statements and 790 branches, with zero misses. Webserver tests and hardware behavior were not retested.
