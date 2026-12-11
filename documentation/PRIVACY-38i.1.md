# Phase 38i.1 — Configurable messaging recipients

Replace fixed recipient slots with optional JSON `TEXT_RECIPIENTS` and `TEXT_DEFAULT_RECIPIENT`. Menu order follows the mapping; the first entry is the default if no default is specified. An empty mapping disables the touchscreen messaging shortcut. Successful sends retain the last selected recipient. Configuration diagnostics redact both settings. Invalid mappings or unknown defaults fail startup without exposing values.

The private migration is distributed separately; back up the current INI and merge any local changes made since the source snapshot. Do not commit the private archive or INI. The personal launcher is unchanged. Other personal references remain for subsequent privacy phases.

Headless Python regression: 363 tests passed; 3154 statements and 856 branches, none missed. Private and example recipient settings validated with the production parser. No live messaging, GUI or hosted CI tests performed.
