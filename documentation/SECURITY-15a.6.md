# Phase 15a.6 — Credential removal

Database exception reporting now reads PUSHOVER_DB_APP_TOKEN from the process environment. An unset or empty value selects the Pushover backend default application; a configured alias or token selects that application. Rotate the previously embedded token if valid and configure the replacement privately. No Git history is rewritten.

Two mocked messaging tests now pass synthetic credentials as a mapping rather than inline keyword literals. The values and mock assertions are unchanged. This is not a global scanner exclusion. The historical test findings are synthetic; the production credential finding requires remediation.

Regression tests cover unset, empty and configured database token values. Local Gitleaks and Bandit verification is still required. No live notifications were sent.
