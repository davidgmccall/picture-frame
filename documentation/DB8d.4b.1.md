# DB8d.4b.1 — Scanner read recovery

Baseline fd77bf4. Scope the 40-attempt read policy to standalone main using a context variable, restored in finally. GUI remains one attempt, ordinary reads four. Each attempt caps the existing busy handler at 250 ms, with 50 ms between attempts. Nominal scanner budget 11.95 seconds; not a hard wall-clock deadline. Active transactions and non-lock errors are not replayed. No journal or schema changes. Persistent contention still propagates; controlled scanner failure and shell exit handling are later phases.

Regression tests exercise real separate-process exclusive locks with deterministic release and bounded attempts. AST fixtures supply ContextVar. Full coverage and deployment remain to be verified.
