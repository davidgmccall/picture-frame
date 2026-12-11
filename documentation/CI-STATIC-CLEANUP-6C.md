# CI Phase 6c — Redundant code and static-analysis cleanup

## Scope

Baseline: the 199-file audited publication candidate (archive SHA-256
`12668d436bec357f58186b80d6727622e530aff03df62bf13ac0bfd89d33d596`),
with verified Phase 6a and 6b increments applied. No configuration defaults,
public interfaces, dependency pins, SQL behavior, or coverage settings change.

## Ruff findings

The remaining 25 original findings were reviewed by source inspection:

| Rule | Original remaining | Addressed | Retained |
| --- | ---: | ---: | ---: |
| E402 | 13 | 8 | 5 |
| E702 | 1 | 1 | 0 |
| E731 | 2 | 2 | 0 |
| F401 | 2 | 2 | 0 |
| F541 | 1 | 1 | 0 |
| F841 | 6 | 6 | 0 |
| Total | 25 | 20 | 5 |

These are expected counts, not new scanner measurements. The eight E402
findings in `tests/test_database_utilities.py` resulted from the module
docstring appearing after an import; place it first. Retain the five E402
locations in `picture-frame.py` (original lines 54, 55, 63, 64, 136) to avoid
reordering the existing initialization around the hardware search path,
optional hardware imports, logging setup, and configuration. This is a
conservative decision, not a claim that every late import is indispensable.
The early host-local bytecode cache selection is untouched.

Split the compound test assertion; replace benchmark lambda assignments with
local functions; remove unused imports and local bindings without removing the
underlying mocks. Replace the literal f-string in `_finishInitialization`
with the identical string. Preserve the collage benchmark's resized-image
references explicitly as `_resized`: releasing the references early would
change the peak-RSS measurement's workload.

## Vulture findings

All 27 original findings are classified below (line numbers refer to Phase 6
output). Four unused-variable findings are addressed; 23 are retained.

| Source / original location | Count | Disposition |
| --- | ---: | --- |
| `ci/supply_chain.py:29` | 4 | Retain urllib redirect override and its interface arguments. |
| `envconfigparser/parser.py:31` | 1 | Retain configparser interpolation hook. |
| `picture-frame.py:268,656` | 2 | Retain thread handles: `join_workers` obtains them dynamically. |
| `pictureframe/source_watch.py:227` | 2 | Retain context manager protocol parameters. |
| `picturesDB5.py:109,250` | 2 | Retain context manager protocol parameters. |
| `picturesDB5.py:145` | 1 | Retain SQLite `row_factory`. |
| `tests/test_display_environment.py:72` | 2 | Retain false-valued widgets discovered via `vars(self)` in brightness updates; explain their purpose. |
| `tests/test_display_navigation.py:394` | 1 | Mark unused positional mock callback arguments with underscores. |
| `tests/test_display_workers.py:269,288` | 2 | Mark unused positional mock callback arguments with underscores. |
| `tests/test_frame_remaining.py:48` | 1 | Retain special-method mock for section iteration. |
| `tests/test_gui_menus.py:86` | 1 | Assert the number of BooleanVar constructions (five). |
| `tests/test_pushover_integration.py:32–34` | 3 | Retain module attributes consumed by the externally loaded backend. |
| `unbuflogger/logger.py:50,82,83,85,86` | 5 | Retain LogRecord attributes consumed by logging and formatter. |
| Total | 27 | 4 addressed, 23 retained. |

No new `noqa`, `nosec`, Vulture whitelist, Gitleaks exception, or coverage
exclusion is introduced. Scanner results need confirmation on clevo.

## Verification

An initial full regression passed all 483 tests (four optional skips) but
failed the strict coverage gate after removal of the two apparently unused
brightness-test attributes. Two branch paths (`897->903`, `905->894`) were
uncovered. Restoring the fixtures preserves the intended absent-widget checks.
The final full regression is required before release. The two benchmark smoke
tests cover image loading/adjustment and collage memory lifetimes, not
performance comparisons. CI helper tests and artifact pin checks are separate
from the application's coverage measurement.

Final local verification (Python 3.13.5, existing Source Monitor v1.0.0
source dependency): 483 discovered, 479 passed, four optional skips, 3,578
statements and 1,008 branches at 100% coverage. All 14 CI helper tests passed;
artifact pin check passed; image-load and both collage-memory smoke cases
passed. The final patch introduces no production behavior changes beyond
removing redundant f-string syntax. Ruff and Vulture were not available in
this environment; clevo must confirm the expected finding counts. The locked
Python environment, credential rescan, hosted CI, and physical display
verification are not repeated by this increment.
