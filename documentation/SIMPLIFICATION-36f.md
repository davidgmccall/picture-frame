# Phase 36f — Browser simplification

- Make spinner visibility branches mutually exclusive with if/else.
- Consolidate non-spinner fixed-route click handlers (review, restart, remainingSecs) in one explicit route mapping. Preserve /noop for remainingSecs.
- No server protocol, CSS, image refresh, or command serialization changes.

Validation: node --check frame.js passed. npm test: 18 passed, one HTTP integration test failed because Express is unavailable. Python: 348 tests passed in 4.480 seconds; 3066 statements and 830 branches, none missed. Live browser and hardware not tested.
