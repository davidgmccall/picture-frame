# Phase 17e.2b–c — Prepared grow-transition source and lifecycle

Baseline release: Picture-frame v1.0.3 (`f8ec7f3058b63a36de3dce8d1441a81e1d80e958`), with accepted Phase 17b–d, 17e.1b, 17e.1c and 17e.2a changes. Apply the incremental patch without replacing unrelated working-tree files.

## Implementation

- Grow transitions check RGBA opacity once per source and canvas size, retaining at most one owned RGB copy per display. Mixed-alpha and non-RGBA sources use native resizing; negative opacity results are remembered for the same transition.
- Each resized RGB intermediate is converted back to RGBA before Tk image creation. Both intermediates are explicitly closed on success or failure. No-resize and slide paths retain the borrowed source. All original geometry, interpolation, timing and completion rules remain unchanged.
- `clear_prepared()` removes the cached state and closes only its owned RGB copy. Release on normal grow completion, new transition, missing image, transition error, normal paint, source resize/replacement/addition, collage cancellation, disabling animation, and shutdown/restart. A changed canvas size or source identity invalidates the old copy on the next transition tick; no extra Tk event binding is introduced.
- Prepared pixels assume the display's current source is immutable during a transition. The existing display methods replace images rather than modifying their pixels in place; any future in-place editing path must explicitly invalidate the prepared source. No global image or frame cache is introduced.
- The benchmark freezes the prior transition control flow and native resizing behavior, retains the earlier per-frame and prepared candidates, and adds the actual production `current` method. It verifies all 17 geometries at small size and full-size slide/grow pixels, completion, source ownership and production cache release. Real Tk timing is available through Xvfb.

## Local verification

Python 3.13.5 / Pillow 12.3.0, reconstructed source tree: 22 transition tests passed; 432 complete Python tests discovered, 428 passed, 4 optional offline Pushover fixture tests skipped. Coverage: 3449 statements, 966 branches, 100% of each. A local copy of the Source Monitor implementation from its 16j.3b increment was used as an external dependency; its separate tests were excluded. The reconstructed tree has seven extra OpenWeather statements compared with the user's previous 3.14.4 report; confirm exact counts on the deployment. Initial shutdown tests failed because their AST fixture omitted the new helper; both fixtures were corrected and the notification-failure test now verifies actual prepared-source cleanup. Holiday Display and JavaScript suites were not rerun locally. Existing Phase 17e.1c bytecode tests passed as part of the Picture-frame run.

Full-size (1440×1080 image, 1920×1080 canvas, 12 configured steps, 13 actual ticks):

| Case | Native ms | Current ms | Native/current |
| --- | ---: | ---: | ---: |
| Opaque grow, simulated canvas (3 rounds) | 271.463 | 142.152 | 1.91x |
| Opaque grow, Tk/Xvfb (2 rounds) | 331.812 | 214.163 | 1.55x |
| Mixed grow, simulated canvas (3 rounds) | 358.013 | 306.943 | 1.17x |
| Mixed grow, Tk/Xvfb (2 rounds) | 518.721 | 565.146 | 0.92x |
| Opaque slide, Tk/Xvfb (2 rounds) | 25.216 | 23.723 | 1.06x |
| Mixed slide, Tk/Xvfb (2 rounds) | 239.645 | 239.588 | 1.00x |

All preflight pixel and geometry comparisons passed. The short mixed-alpha Tk run was approximately 9% slower, with a slower worst tick; repeat on target hardware before final acceptance. This path still pays a single opacity check. The simulated results do not establish an improvement for transparent images. Real Tk timing excludes inter-frame scheduling delays. Physical Raspberry Pi rendering was not tested.

## Next acceptance gates

Repeat complete regression and coverage with the offline Pushover fixture and the installed Source Monitor release. Verify all transition modes, interruption, navigation, canvas resizing and collage behavior on the actual displays. Measure peak RSS and sustained/cancelled transition resource stability in 17e.2d: one retained RGB copy may increase peak memory by approximately 5.93 MiB for a 1440×1080 Pillow image, but actual peak RSS must be measured. No dependency, database or configuration changes. Retain existing private launchers and local test-runner modifications.
