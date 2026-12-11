# Phase 37e.1 — Missing image records

On image loading, a FileNotFoundError from stat triggers atomic removal of the picture path and associated people links, provided its containing directory is accessible. Other filesystem errors and corrupt images do not trigger deletion. Missing parent directories are conservatively retained to avoid deleting records during a disconnected photo tree. No image files are deleted. Existing navigation and failure cache remain in place. A subsequent scan can reimport restored files. The directory check cannot guarantee against every transient filesystem failure or race.

Tests: 358 passed in 4.657 seconds; 3,143 statements and 848 branches, 100% coverage of both. Added actual SQLite deletion test and display tests for missing file, missing parent and permission error. Live GUI, JavaScript and benchmarks not rerun.
