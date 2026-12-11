# Phase 7f.7 — People menu marker consolidation

Extract the repeated label-marker update in `Display.assignGroup` and `Display.assign_people` into `_markPersonMenu`. Preserve the exact menu read/write order, selection updates, person-name suffix, database publication and web messages. Do not change existing selection policies or public interfaces.

The strengthened regression exercises clearing, selecting a known group, selecting individuals, and clearing an unknown group; it checks ordered widget calls and labels as well as publication. Existing startup import ordering and dependency locks remain unchanged.

Local verification: 91 focused tests passed (display remaining, GUI menus, display workers, Pushover integration and source watch); all three changed methods have full focused statement and branch coverage. All 18 CI tests and both CI dependency locks passed; supply-chain check passed. The full coverage run was interrupted by a local timeout; the target verifier retains all regression, coverage, deployment and static analysis gates. Pushover v1.1.0 and SourceMonitor v1.0.0 are the same verified GitHub sources as phase 7f.6. No runtime dependency changes.
