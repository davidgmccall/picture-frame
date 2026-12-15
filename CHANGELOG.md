# Changelog

Notable changes to Picture Frame are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and version numbers
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.11.1] - 2026-12-15

### Fixed

- Reload the web preview when automatic EXIF orientation changes to explicit manual orientation, even if the catalog rotation angle is unchanged. Preserve the displayed angle and filename labels.
- Add Python and browser regression tests for mirrored and unmirrored orientation, preview pixels and delayed command responses.

### Upgrade notes

- Restart the frame normally to deploy the updated web files, then reload the browser. No catalog migration or private configuration changes are needed. See [WEB-ROTATION-1](documentation/WEB-ROTATION-1.md).

<!-- DETECT-6:start -->
## [2.11.0] - 2026-12-15

### Added

- Orientation-sensitive local detection caches and portable, content- and recipe-bound detection results.
- Bounded bulk detection, resumable checkpoints and safer catalog availability handling.
- Conservative missing-file audit, verified relocation receipts and backup retention helpers.
- Document optional OCR, face detection and separately provisioned fleet recovery.

### Changed

- Preserve missing catalog identities during routine scans; review explicit cleanup and relocation independently.
- Keep DELETE as the default database creation mode, with host-specific WAL opt-in for new local catalogs.
- Preserve manual visibility, orientation and synchronization history when refreshing derived detection caches.

### Verification and upgrade notes

- Local qualification: 1,647 application tests, 30 tooling tests, 20 deployment tests and 27 JavaScript tests passed; 100% coverage in their respective measured scopes.
- Existing private INIs, catalogs and scheduled fleet deployments are not replaced by this release. See [detection operations](documentation/DETECTION-OPERATIONS.md) and [release preparation](documentation/DETECT-6b.md).
- Publication requires successful hosted CI for the final release commit and matching annotated tags on both hosts.
<!-- DETECT-6:end -->

## [2.9.0] - 2026-12-07

### Added

- Face-centered zoom for single photos starts with the full image fitted,
  then moves toward the detected face or group. Zoom is capped to keep
  faces visible. Photos without current face bounds use centered zoom.
- The periodic `picturesDB5.py` scan can detect faces locally with YuNet
  in bounded batches. Saved face bounds are refreshed when the photo,
  orientation, or model changes.

### Upgrade notes

- Existing catalogs gain the face cache columns automatically. Configure
  `FACE_SCAN_MODEL` on the scanner and enable `FACE_ZOOM` on the display
  to opt in. The scanner requires a compatible OpenCV build and NumPy.
- The face-centered zoom physical-screen trial passed on `raspad`.

## [2.8.0] - 2026-12-07

### Added

- **Image → Review Text-Only Photos** lists photos skipped by the OCR filter.
  **Keep in Slideshow** restores a selected photo and saves the exception
  across scans without changing its manual visibility or orientation.
- Frames running this release can sync Keep decisions through their existing
  catalog import directory.

### Fixed

- Create missing catalog edit inboxes and compare peer hostnames exactly so
  menu edits from `raspad` also reach `raspad5`. Resolve the Camera Uploads
  spelling used by the receiving catalog when the photo is already present.
- Log temporary SQLite catalog locks once, confirm when catalog reads recover,
  and send the usual error notification if contention lasts 30 seconds.

### Upgrade notes

- Picture Frame adds the Keep table automatically when it opens the catalog.
  On a mixed-version fleet, set `SYNC_TEXT_KEEPS = False` until the receiving
  frames support Keep decisions.
- The **Review Text-Only Photos** and **Keep in Slideshow** physical-screen
  trial passed on `raspad`.

## [2.7.0] - 2026-12-06

### Added

- Review text-only image candidates with `picturesDB5.py --review-text`.
- Optionally classify a bounded batch during each catalog scan and skip
  current text-only flags in the slideshow, anniversary picks, and collages.
  Existing **Do Not Show** choices remain intact.

## [2.6.1] - 2026-12-06

### Changed

- **Animation → Force Collage → Random Collage** gives each two-, three-,
  four-, and five-photo layout a 25% chance. A three-photo draw is retained
  while its photo selection runs in the background.

### Verification

- All 597 application tests passed with 100% statement and branch coverage.
- Local Tk checks exercised all four random outcomes and each direct
  collage menu choice. The RasPad physical-screen trial passed.

## [2.6.0] - 2026-12-06

### Added

- Apply an image's EXIF orientation, including mirrored orientations, when
  its saved catalog rotation is 0° and it has no manual override. Existing
  nonzero manual rotations retain their current behavior.
- Use the same orientation for the physical display, web preview, and
  three-photo collage placement. Source files and saved angles are
  preserved. The photo information shows the applied EXIF transform or
  the saved manual angle.
- The Rotate menu turns the photo from its displayed orientation and saves
  the result as a manual override, including mirrored photos and turns
  that land on 0°.
- Group the manual collage choices under **Animation → Force Collage** and
  add direct choices for four- and five-photo layouts.
- Rename **Allow Repeats** to **Schedule** to reflect its brightness and
  repeat-hour controls.

### Verification

- All 595 application tests passed with 100% statement and branch coverage.
- Local previews compared real photos before and after EXIF correction.
  Tests covered saved rotations, explicit manual zero, and mirrored
  overrides, including catalog migration and import.
- The RasPad physical-screen trial confirmed the correction, photo
  information, and Rotate menu behavior.

## [2.5.3] - 2026-12-06

### Changed

- Label exact anniversary photos **On this day** and nearby anniversary
  photos **Around this day**. Regular photos show the date alone.
- Preserve each photo's anniversary flag while it loads, and wrap the
  label onto two lines when a collage panel is too narrow.

### Verification

- Local Tk previews checked both labels in single photos and collages.
  The RasPad physical-screen trial confirmed the labels looked good.

## [2.5.2] - 2026-12-06

### Changed

- Show each collage photo's date inside its own image. The center photo
  keeps its date centered along the bottom edge as it zooms.
- Use matching bottom-centered date text for single photos. Dates choose
  light or dark text based on the photo behind them, with a contrasting
  shadow and a transparent background.
- Remove the separate date overlay. Photos with unknown dates remain
  unlabeled.

### Verification

- Local Tk previews covered the single-photo view and all four collage
  sizes. The RasPad physical-screen trial confirmed the dates looked good.

## [2.5.1] - 2026-12-06

### Changed

- With **Allow Collage** enabled, each new layout has a one-in-three
  chance of showing a single photo. Each two-, three-, four-, and five-photo
  layout has a one-in-six chance.
- After a collage finishes, the slideshow draws the next layout immediately.
  A single photo appears at that point only when drawn.

### Verification

- All 581 application tests passed with 100% statement and branch coverage.
- The RasPad physical-screen trial confirmed the revised layout mix.

## [2.5.0] - 2026-12-06

### Added

- **Animation → Force Collage: Three-Photo Layout** shows a large photo on
  the left and two stacked on the right. It prefers a portrait on the left
  and two landscapes on the right, based on their saved rotation. Other
  eligible photos fill any remaining slots. All three photos slowly zoom
  within their panels.
- The catalog stores each photo's original width and height. The periodic
  `picturesDB5.py` scan fills missing dimensions in batches and refreshes
  them when files change. The collage reads image headers when stored
  dimensions are unavailable.

### Changed

- Automatic collages now choose among the two-, three-, four-, and five-photo
  layouts when **Allow Collage** is enabled.

### Verification

- All 580 application tests passed with 100% statement and branch coverage.
- The RasPad physical-screen trial confirmed the three-photo layout and
  automatic selection of both the two- and three-photo layouts. The backfill
  recorded dimensions for 46,291 of 46,292 catalog entries, and SQLite's
  integrity check passed.

## [2.4.1] - 2026-12-06

### Changed

- Both photos in a two-photo split now slowly zoom in place. They keep
  growing after they meet, with excess clipped at the center seam and canvas
  edges so the two photos cannot overlap.

### Verification

- Local real Tk checks covered portrait pairs, landscape pairs, and both
  mixed-pair arrangements. The RasPad physical-screen trial passed.

## [2.4.0] - 2026-12-06

### Added

- Choose **Animation → Force Collage: Two-Photo Split** to display the next
  two photos, even when automatic collages are turned off. Portrait pairs
  appear side by side, landscape pairs stack, and mixed pairs use the
  arrangement with the most combined visible photo area. Both photos retain
  their original aspect ratios.
- The original **Force Collage** option and automatic collage selection
  continue to use the four- and five-photo layouts.

### Verification

- 566 application tests passed with 100% statement and branch coverage.
- Real Tk checks on RasPad covered portrait and landscape pairs, both
  mixed-pair arrangements, and alignment on an odd-sized canvas. The
  RasPad physical-screen trial also passed.

## [2.3.1] - 2026-12-06

### Changed

- Use the Help menu's 20-point font for the About text and OK button. Size
  the button to its label, show the build number as `Version: v2.3.1`, and
  use the window title alone for About Picture Frame.

### Verification

- Verified the font, Version label, and single body label in real Tk.
- The RasPad physical-screen trial confirmed the revised dialog was readable
  and looked good on the device.

## [2.3.0] - 2026-12-06

### Added

- Add left-to-right and right-to-left wipes to the slideshow rotation for
  single-photo changes. Both photos stay in place while the incoming photo and
  its background are revealed. A manual step interrupts the wipe.
- Show the bundled build version, start time and uptime in **Help → About
  Picture Frame**. About closes when the inactivity timer resumes the slideshow.

### Fixed

- Keep the photo date in a compact badge over the image so opening the menus
  and resuming playback do not cover the date or add a full-width black strip.
- Update the Help entries to describe press-and-hold and double- or triple-tap
  behavior.

### Verification

- 564 application tests passed with 100% statement and branch coverage.
- In eight real-Tk virtual-display runs per case on the RasPad Pi 4 at
  1280×800, the wipes took 0.39–0.49 seconds of median rendering work and
  peaked at about 80–86 MiB of app RSS.
- The RasPad physical-screen trial confirmed both wipe directions, the photo
  date without the black strip, and About closing when playback resumes.

## [2.2.0] - 2026-12-06

### Added

- Add a crossfade to the slideshow rotation for single-photo changes. The
  photos and their backgrounds blend in place through up to 24 fade steps.
  Portrait-to-landscape changes keep their framing. A manual step interrupts
  the fade and displays the selected photo. Collages use the existing
  transitions.

### Verification

- 559 application tests passed with 100% statement and branch coverage.
- Real Tk tests on RasPad covered mixed orientations, letterboxing, odd canvas
  dimensions and manual stepping. The physical-screen trial confirmed the
  fade looked good, including portrait-to-landscape changes, and manual
  stepping worked.
- In eight virtual-display runs per case on the RasPad Pi 4 at 1280×800, the
  crossfade took 1.41–1.43 seconds of median rendering work and peaked at
  83–88 MiB of app RSS. The median slowest frame took 87–111 ms.

## [2.1.0] - 2026-12-06

### Added

- Add left and right push transitions to the slideshow rotation. The outgoing
  photo or collage moves offscreen while the incoming photo moves into place.
  A manual step interrupts the push and displays the selected photo.

### Verification

- 556 application tests passed with 100% statement and branch coverage.
- Real Tk tests on RasPad covered both directions, portrait-to-landscape
  changes, four- and five-photo collages, and manual stepping during a push.
- On the RasPad Pi 4 at 1280×800, the virtual-display benchmark measured
  40–86% more rendering time and about 2–6 MiB more peak process memory for
  pushes than for slides. The physical-screen trial confirmed both directions
  and manual stepping worked.

## [2.0.0] - 2026-12-06

### Breaking changes

- Web commands require POST with `X-Frame-Command: 1`. Legacy GET commands
  return 405. Shutdown and reboot also require `X-Frame-Power: confirmed`.
  The bundled browser interface sends the headers automatically. Update
  external scripts using the [upgrade guide](documentation/WEB-COMMAND-SECURITY.md#upgrading-from-v1x).

### Added and changed

- Support optional HTTP Basic authentication, a bind address and a Host
  allowlist for the web interface.
- Update existing external web directories at startup with managed backups,
  rollback and checks for conflicting files.
- Add menu controls for automatic collages and the clock and weather pane.
  Size the information pane to its contents and retry fullscreen startup when
  the window manager has yet to confirm it.
- Share locked dependency installation, audits and coverage verification
  between GitHub Actions and GitLab CI.

### Verification

- Both providers passed the Phase 8c application, tooling, deployment and
  JavaScript coverage gates on `1fa4313`. Live Python and npm audits reported
  zero findings. See the [Semgrep review](documentation/SEMGREP-REVIEW-2.0.0.md)
  for the separate static analysis results.
- Verified all tracked release files on `raspad`, `raspad5`, and `framepi5`.
  Hands-on display and hardware checks passed on all three, including the web
  controls on `framepi5`.

## [1.0.3] - Release candidate

### Changed

- Monitor selected Python, active frame INI and web sources independently of animation.
- Coordinate settling across application, deployed web and editable dependency roots.
- Validate changed files before restart; retain the pending batch on validation or scan failure.
- Abort process replacement when worker joins or web-server termination fail; preserve manual restart and add `--no-auto-restart`.

### Tests

- 411 Python tests passed, 3,394 executable statements and 948 branches, with 100% coverage. All 21 JavaScript tests passed with 100% line, branch and function coverage. All Python tests ran without skips.
- Combined security and dependency checks passed with the documented audit scope and exclusions.
- Desktop live restart reported working; physical hardware verification remains separate.

## [1.0.2] - 2026-11-30

### Security and reliability
- Make Pushover notifications optional and isolate backend failures and duplicate-limit exits from the display and database processes. Configure database notification application selection outside source code.
- Replace shell-based power and priority commands with explicit subprocess arguments; resolve the Node executable and preserve all three communication pipes.
- Retain certificate verification for network requests, restrict weather requests to fixed HTTPS endpoints, reject redirects and validate icon identifiers.
- Use private user-specific fallback log storage rather than predictable shared temporary paths.
- Restrict dynamic SQL fragments to reviewed fixed clauses and generated placeholders; retain SQLite parameter binding.
- Improve exception diagnostics at canvas and notification boundaries and narrow output-stream error handling.
- Record targeted Bandit reviews and exact historical Gitleaks exclusions for revoked credentials and synthetic fixtures. Existing Git history is preserved.

### Tests
- Add offline Pushover integration, credential configuration, log safety, SQL parameter binding, HTTP validation and real isolated Node subprocess regression tests.
- Local verification: 385 Python tests and 21 JavaScript tests; 100% Python statement/branch and JavaScript line/branch/function coverage. No outstanding findings in the recorded normal security scans.

See [detailed release notes](documentation/CHANGELOG.md).

## [1.0.1] - 2026-11-29

### Added

- GitHub Actions status badge in the README.

### Changed

- Updated GitHub Actions checkout, Python setup, Node.js setup and artifact
  upload actions to versions using the Node.js 24 action runtime.
- Disabled automatic package-manager caching in the GitHub Actions Node.js
  setup steps, retaining explicit dependency installation.

### Fixed

- Made the logger's wireless-file detection regression test independent of
  the host environment, allowing the Python 100% coverage gate to pass on
  GitHub-hosted runners as well as in the local test environment.

### Security

- Updated the web server's locked `proxy-addr` dependency from 2.0.7 to
  2.0.8 to address GHSA-jqcg-44mw-7w3h, retaining Express 4.22.3.
- Raised the minimum supported `requests` version to 2.33.0 to address
  PYSEC-2026-1872 and PYSEC-2026-2275.

## [1.0.0]

Initial public release.

### Added

- Python/Tkinter slideshow with animated transitions, collages, photo history,
  rotation and review controls.
- SQLite photo catalog with metadata scanning, people and group filtering,
  and anniversary selection.
- Optional Node.js web interface for image previews and remote frame controls.
- Configurable brightness, bundled solar graphics, and optional weather,
  messaging and Raspberry Pi hardware integration.
- Example configuration files, installation instructions and public launcher.
- Automated Python and JavaScript regression tests with strict coverage gates,
  CI workflows and GitLab status badges.
- MIT license.

[Unreleased]: https://github.com/davidgmccall/picture-frame/compare/v2.6.0...main
[2.6.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.6.0
[2.5.3]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.5.3
[2.5.2]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.5.2
[2.5.1]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.5.1
[2.5.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.5.0
[2.4.1]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.4.1
[2.4.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.4.0
[2.3.1]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.3.1
[2.3.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.3.0
[2.2.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.2.0
[2.1.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.1.0
[2.0.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v2.0.0
[1.0.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v1.0.0
