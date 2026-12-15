# DETECT-6a.1b.1 — Portable relocation branch coverage

The original 6a.1b run on clevo passed all 88 tests and covered every
statement, but reported three missing branch arcs (99.46%). Each arc
corresponds to a single-line conditional raise already exercised by the
suite. Split those three guards across separate lines in
`relocation_automatic.py` and `relocation_reconcile.py`. The Python ASTs
(excluding source locations) are identical before and after. No changes
to conditions, exceptions, transaction semantics, or runtime policy.

This package supersedes 6a.1b and installs its 30 additional tests with
the two formatting changes only after the target Python interpreter
reports zero missing statements and branches. It preserves the original
100% gate and adds no coverage pragmas or exclusions. On CPython 3.13.5,
Coverage.py 7.13.3, both CTracer and PyTracer passed 88 tests with 419
statements and 144 branches fully covered. Clevo's Python version/core
is logged by the installer; the exact clevo measurement remains to be
verified. Original source bytes are saved before replacement. No photos,
catalogs, schedules or private runtime files are modified. Full repository
verification remains separate.
