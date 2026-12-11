# Phase 35b — Bounded webserver messages

Limit individual incoming newline-delimited messages to 65536 bytes. Reject oversized lines and discard their continuation through the next newline, preserving subsequent commands. The read chunk remains bounded at 65536 bytes; temporary combined buffers may reach 131072 bytes. Applies to stdout and stderr. No protocol changes for normal commands.

Regression: 345 Python tests passed in 4.519 seconds; 3044 statements and 824 branches, all covered. Live browser and hardware not tested. Oversized messages return None, so subsequent buffered commands may wait until the next polling cycle.
