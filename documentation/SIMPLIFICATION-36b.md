# Phase 36b — Consolidate duplicate cursor execution

Connection.select now delegates parameter handling to CursorWrapper.execute, retaining cursor cleanup on failure. The isolated failure test now exercises the real Connection.select method. 348 tests passed; 3070 statements and 832 branches, all covered. Live hardware and HTTP integration were not tested.
