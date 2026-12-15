# Picture Frame

[![GitHub Actions](https://github.com/davidgmccall/picture-frame/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/davidgmccall/picture-frame/actions/workflows/tests.yml)

[![GitLab pipeline](https://gitlab.com/davidgmccall-group/picture-frame/badges/main/pipeline.svg)](https://gitlab.com/davidgmccall-group/picture-frame/-/pipelines)
[![Python coverage](https://gitlab.com/davidgmccall-group/picture-frame/badges/main/coverage.svg?job=python-tests)](https://gitlab.com/davidgmccall-group/picture-frame/-/pipelines)
[![JavaScript coverage gate](https://img.shields.io/badge/JavaScript%20coverage%20gate-100%25-blue)](https://gitlab.com/davidgmccall-group/picture-frame/-/pipelines)

<!-- phase-15b.2-verification:start -->
![Recorded Python tests](https://img.shields.io/badge/recorded%20Python%20tests-1647%20passing-brightgreen)
![Recorded Python coverage](https://img.shields.io/badge/recorded%20Python%20coverage-100%25-brightgreen)
![Recorded JavaScript tests](https://img.shields.io/badge/recorded%20JavaScript%20tests-27%20passing-brightgreen)
![Recorded JavaScript coverage](https://img.shields.io/badge/recorded%20JavaScript%20coverage-100%25-brightgreen)

Recorded local DETECT-6 qualification (2026-12-15; Python 3.13.18): **1,647 Python application tests passed with no skips**, with all 11,006 statements and 3,536 branches covered. All 30 CI tooling tests and 20 deployment tests passed with 100% statement and branch coverage. All 27 JavaScript tests passed with 100% line, branch and function coverage. Hosted CI is checked against the exact release commit on both repository hosts.
<!-- phase-15b.2-verification:end -->

The v2.11.1 maintenance release fixes browser preview refresh after manual orientation changes. See [WEB-ROTATION-1](documentation/WEB-ROTATION-1.md). The recorded DETECT-6 counts above are historical; the maintenance release must pass the same full coverage and hosted CI gates.

<!-- phase-15b.3-release:start -->
**Release version:** `v2.11.1`. See the [changelog](CHANGELOG.md#2111---2026-12-15) and [v1.x upgrade guide](documentation/WEB-COMMAND-SECURITY.md#upgrading-from-v1x). Published releases: [GitHub](https://github.com/davidgmccall/picture-frame/releases) and [GitLab](https://gitlab.com/davidgmccall-group/picture-frame/-/releases).
<!-- phase-15b.3-release:end -->

A Python/Tkinter digital picture frame for Linux desktops and Raspberry Pi systems, with a SQLite photo catalog and an optional Node.js browser interface.

Open **Help → About Picture Frame** to see the build version, start time and
uptime. Set [VERSION](VERSION) to the release version without the leading
`v` before tagging.

## Features

- Automatic photo selection, animated transitions, and collage display.
- Photo history navigation, rotation, review, and visibility controls.
- People and group filtering, anniversary selection, and XMP metadata scanning.
- Time-based brightness and optional ambient light and temperature sensors.
- Optional OpenWeather display, Pushover notifications, and picture messaging.
- Browser-based slideshow controls, image preview, and application restart.
- Database snapshots, integrity validation, and runtime health diagnostics.

## Requirements

- Linux with a graphical desktop and Python 3 with Tkinter.
- Pillow, pytz, requests, psutil and Source Monitor for the core application.
- Python XMP Toolkit and the system Exempi library for photo scanning.
- Node.js 22 recommended (18.2 or newer for the server) and npm for browser controls.
- Optional hardware modules and service credentials for additional features.

## Installation

For a fresh installation on Debian or Ubuntu (skip the clone and `cd` commands if you already have a checkout):

```bash
sudo apt install python3 python3-venv python3-tk libexempi8 git
git clone https://gitlab.com/davidgmccall-group/picture-frame.git
cd picture-frame
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-scan.txt
python -m pip check
```

For a display-only installation, use `python -m pip install -r requirements.txt` instead; Exempi is only needed for metadata scanning. For optional MMS messaging, run `python -m pip install -r requirements-messaging.txt`. This includes a legacy ClickSend SDK fetched from Git. The optional Pushover and hardware modules are not bundled as required dependencies. For coverage and benchmarks, additionally install `python -m pip install -r requirements-dev.txt`. Python dependencies are not fully version-locked; use a tested environment for deployment.

For optional notifications, use the separately maintained [Pushover project](https://github.com/davidgmccall/pushover). Version 1.1.0 supports standard Python installation. Install a verified wheel from the project releases using the frame's Python interpreter, or install a reviewed checkout in editable mode:

```bash
python3 -m pip install /path/to/dgm_pushover-1.1.0-py3-none-any.whl
# Alternative for development (use instead of the wheel):
# python3 -m pip install -e /path/to/pushover
export PUSHOVER_CONFIG_FILE="/absolute/private/path/pushover_secrets.py"
```

Set the configuration path in the actual launcher or service environment. Use only a trusted private Python configuration file; keep credentials outside Git. No custom `PYTHONPATH` or legacy `local-pushover.pth` file is needed. Notifications remain optional; backend failures do not terminate the frame, and duplicate suppression does not request process exit by default. Use `--nopushover` to disable notifications entirely. Database exception notifications use the backend default application unless `PUSHOVER_DB_APP_TOKEN` is set in the process environment to a configured application token or alias.

For the web interface, install Node.js and npm. For a repository-direct web directory or to run the JavaScript tests, install the locked repository dependencies:

```bash
(cd webserver && npm ci)
```

## Configuration

Copy the example files without overwriting any existing configuration:

```bash
[ -e picture-frame.ini ] || cp picture-frame.ini.example picture-frame.ini
[ -e picturesDB5.ini ] || cp picturesDB5.ini.example picturesDB5.ini
mkdir -p "$HOME/Pictures/picture-frame" \
  "$HOME/.local/share/picture-frame/icons" \
  "$HOME/.local/share/picture-frame/mms"
```

Both INI files use `[DEFAULT]` settings with optional hostname-specific overrides (use the output of `hostname`). Environment variables such as `${HOME}` are expanded. Keep the two files' `LOCAL_DIR` and `FRAME_DB` values consistent. Use absolute paths; directory settings are normalized with a trailing slash.

| Setting | Purpose |
| --- | --- |
| `LOCAL_DIR` | Photo library root |
| `FRAME_DB` | SQLite catalog path |
| `ICON_DIR` | Directory for weather icons and optional solar icon overrides |
| `IMPORT_DIR` | Optional database exchange directory; `None` disables it |
| `WEB_DIR` | Absolute path to the repository's `webserver/` or an existing external runtime directory; empty disables it |
| `VIEW_DURATION` | Photo display duration in seconds |
| `ANIMATION_DURATION` | Animation timing in milliseconds |
| `ALLOW_COLLAGE` | Initial automatic collage setting |
| `SHOW_TIME` | Initial clock and weather panel setting |
| `WEATHER_API_KEY` | OpenWeather API credential |
| `SCAN_EXTS` | List of file extensions scanned by the catalog tool |

**Display menu controls:** `Animation → Allow Collage: Yes/No` enables automatic layout selection for the current session. A single photo has twice the chance of any individual collage size. Turning it off lets an in-progress collage finish; the **Force Collage** submenu still requests a single collage when automatic selection is off. **Four Photos** and **Five Photos** select those layouts directly. **Random Collage** gives each two-, three-, four-, and five-photo layout an equal chance. **Two-Photo Split** shows the next two photos side by side for portrait pairs or stacked for landscape pairs. Mixed pairs use the arrangement that shows both photos with the most combined screen area. Both photos slowly zoom within their halves, with excess clipped at the center and edges. **Three-Photo Layout** shows the next three photos in a large left panel and two stacked right panels. It prefers a portrait on the left and landscapes on the right, and fills any remaining panels with eligible photos. Each panel clips its slow zoom. Photos with known dates show a contrast-aware date inside the image, in both single and collage layouts. Anniversary photos are labeled “On this day” for an exact date match or “Around this day” for a nearby date. `File → Toggle Time` shows or hides the right-hand clock and weather panel. The pane measures its content, respects `INFO_PANE_WIDTH` as a minimum (200 pixels when `None`), and grows for longer labels without shrinking on shorter ones during the session. Restarting restores the INI settings.

**Schedule:** Set night brightness, night and weekday repeat hours, and the
Home Today override.

**Photo orientation:** If the catalog angle is 0° and there is no manual
override, the frame applies EXIF orientation. The photo information shows
the applied EXIF transform or the saved manual angle. The Rotate menu
turns the photo from its current orientation and saves the result, even
when it lands on 0°.

**Fullscreen startup:** the window is constructed while withdrawn, then mapped with a fullscreen request (not a competing maximization request). A bounded startup verification retries at approximately 250 ms and 1 s if fullscreen is not confirmed, and logs a warning after the final check at approximately 2.5 s. Normal menu and exit controls remain available; fullscreen support depends on the desktop window manager.

**Bundled solar icons:** `assets/sunrise-6.gif` and `assets/sunset-6.gif` are included. A file with the same name in `ICON_DIR` takes precedence. Keep `ICON_DIR` writable for downloaded weather icons.

The examples disable the weather panel and web interface initially. The scanner example disables legacy JSON import. The default paths use a shared catalog under `$HOME/.local/share/picture-frame/`. To enable weather, set `SHOW_TIME = True`, configure coordinates and units, and set `WEATHER_API_KEY = ${OPENWEATHER_API_KEY}` after exporting a valid key. Repeated weather failures can trigger a reboot attempt; do not enable this feature with invalid credentials. Messaging recipients are optional: set `TEXT_RECIPIENTS = {"Example": "+15550100001"}` and `TEXT_DEFAULT_RECIPIENT = Example` in your private INI. Leave the mapping empty (`{}`) to disable recipient selection. Keep phone numbers quoted in JSON.

A hostname-specific section is not required when `[DEFAULT]` contains all required settings. Missing or invalid required options are reported by name at startup, without printing their values. `NEW_IMAGE_STEPS` must be a positive integer; `ANIMATION_DURATION` must be a nonnegative integer; `VIEW_DURATION` and `WAIT_SECS` must be finite nonnegative numbers. Zero animation duration is supported.

Scanner name normalization is optional. In private `picturesDB5.ini`, set `PERSON_NAME_RULES` to an ordered Python-style list of `[regex, replacement, ignore_case]` triples (for example `[[r" Smith$", "", True]]`). Rules run in order; `[]` disables all normalization. Without the option, only whitespace around ampersands is removed. Keep personal rules out of public configuration. Invalid rules stop the scanner before database changes.

## First run

Copy photos into the configured photo directory and install the scanner requirements before launching the display. The sunrise and sunset GIFs are bundled; no additional solar graphics are required. Activate the virtual environment, then create or update the catalog:

```bash
source .venv/bin/activate
python picturesDB5.py
./start-picture-frame.bash --nopushover
```

Run the scanner only against an available photo library. Routine scans retain missing catalog identities; explicit cleanup requires separate review. Back up an existing database before scanning or importing. The portable `start-picture-frame.bash` launcher runs in the foreground, works from any working directory, and forwards application arguments unchanged. It uses `python3` from PATH by default; override it with `PYTHON=/absolute/path/to/python ./start-picture-frame.bash --nopushover`. Activate your virtual environment first if applicable. Local deployment wrappers such as `picture-frame.bash` are not distributed.

## Review text-only photos

With Tesseract and the desired language data installed on the scanner host,
run a read-only sample review:

```bash
python picturesDB5.py --review-text --limit 72 > text-review.json
```

The sample includes PNGs and other formats from photos eligible for display.
The report flags candidates using recognized text and image contrast. It
records file paths and summary measurements without retaining OCR
transcripts or changing slideshow visibility.

To populate catalog flags gradually, set `FLAG_TEXT_ONLY = True` in
`picturesDB5.ini` on the scanner host. The periodic scan checks up to
`TEXT_SCAN_LIMIT` eligible new or changed photos per run (48 by default)
using `TEXT_SCAN_LANGUAGE` (default `eng`). If the scheduled scanner cannot
find Tesseract on its PATH, set `TEXT_OCR_EXECUTABLE` to its absolute path. Set `SKIP_TEXT_ONLY = True` in a
frame's `picture-frame.ini` to skip flagged photos in its automatic slideshow,
anniversary picks, and collages. Manual **Do Not Show** choices are stored
separately, and a missing or stale scan result leaves a photo eligible.

Use **Image → Review Text-Only Photos** to browse current OCR skips with the
usual photo navigation. **Image → Keep in Slideshow** saves an exception for
the selected photo. This exception survives a new OCR scan and syncs to other
frames running a build that supports Keep decisions. In a mixed-version
deployment, set `SYNC_TEXT_KEEPS = False` in `picture-frame.ini` to keep
these choices on the current frame. **Review Do Not Show Images** lists
manually hidden photos.

## Face-centered zoom

Set `FACE_SCAN_MODEL` in `picturesDB5.ini` to a local YuNet ONNX model.
Install a compatible OpenCV build with `FaceDetectorYN` and NumPy for the
scanner. The regular catalog scan processes up to `FACE_SCAN_LIMIT` photos
per run (96 by default) and saves normalized face bounds. It refreshes
results when a file, its saved orientation, or the model changes.

Set `FACE_ZOOM = True` in `picture-frame.ini` to use those bounds for
single-photo zoom. The zoom starts with the fitted photo, aims at the face
or group, and caps growth to keep the faces visible. Photos without usable
bounds use the normal centered zoom. Detection runs locally and stores
geometry only.

## Automatic source restart

Source Monitor v1.0.0 is installed from the checksum-pinned wheel in `requirements.txt`. Automatic restart is enabled by default, even when playback is paused. The monitored sources include application Python, the active adjacent `picture-frame.ini`, and, on hosts with the web server enabled at startup, selected bundled and configured web server files, including runtime images and metadata under the bundled `webserver/icons/` and `webserver/favicon/`. Display-only hosts (empty `WEB_DIR`) do not watch or validate web assets and do not require Node.js for automatic source restart. Editable artwork such as `.xcf` and `.psd`, hidden files and development trees do not trigger a restart. The scanner's separate `picturesDB5.ini`, photos, catalogs and generated output are not monitored.

The application polls selected runtime sources every five seconds, independently of playback, and waits for ten seconds without newly observed changes before restarting. Editable local installations of Pushover and Source Monitor are included when identified through their installation metadata; ordinary wheel installations are not monitored. Tests, caches, private Pushover credentials and unrelated directories are excluded. A failed scan or invalid changed file defers restart until the batch passes preflight. Monitoring is metadata-based and validation does not guarantee successful imports or startup. Use `--no-auto-restart` to disable automatic source-triggered restarts; this does not disable normal scheduled or manual operations.

Changed Python, configuration and selected enabled web files are checked before restart (including Node syntax checks for changed JavaScript). Validation warnings identify the affected source path and distinguish a missing Node executable from a missing file; consecutive identical validation warnings are limited to once per minute while validation retries continue. The existing process stops workers and the web server before replacement, retaining the Python interpreter and original arguments. Incomplete worker/server cleanup aborts replacement and exits the display; relaunch it manually or through a service. For a managed external web directory, changing package manifests triggers a staged host-local dependency installation on restart. Repository-direct deployments still require manual npm installation. Manual web restart remains available with `--no-auto-restart`.

## Browser interface

Install the web dependencies with `(cd webserver && npm ci)` if not already installed. Set `WEB_DIR` in `picture-frame.ini` to the absolute path of `webserver/` with a trailing slash. Run `printf '%s/webserver/\n' "$PWD"` from the repository root to obtain the path. Restart the frame; Python launches the Node server automatically. Open `http://localhost:8000/` on the frame or use its LAN address on another device.

For an existing runtime directory outside the repository (for example `$HOME/FramePhotosWeb` or `$HOME/PicturesWeb`), set `WEB_DIR` to that absolute directory instead. Before starting Node, Python automatically deploys changed webserver assets as regular files, including after exec-based restarts, regardless of launcher. Only allowlisted runtime assets are copied from `icons/` and `favicon/`; previously deployed development artwork is removed if its manifest checksum still matches. Existing managed symlinks are migrated automatically, including `node_modules`, which becomes a real host-local dependency directory installed with `npm ci --omit=dev --ignore-scripts`. A fingerprint of both package manifests and the Node version, platform, architecture and ABI determines when to reinstall. The first installation or a changed fingerprint may need registry access; unchanged startups never invoke npm. Dependency installation and validation occur before live assets are modified. A content manifest records ownership, and changed deployments have recoverable before/after snapshots in host-local `~/.local/state/picture-frame/`. Asset-only backups omit unchanged dependency trees; a changed dependency tree is backed up in full. Successful changed deployments retain the five newest valid snapshots per destination, with safeguards for incomplete, pending and damaged backups. A current deployment creates no additional backup. Use `--list-backups` to inspect snapshot sizes and `--prune KEEP` to explicitly reduce retention. Unknown or independently modified files are preserved by refusing conflicting deployment; generated images, logs and unrelated top-level entries are not managed. External directories must already exist; overlapping source/destination trees are refused. Paths resolving inside the repository and empty `WEB_DIR` are left alone. Use `--no-deploy` to bypass deployment for troubleshooting; the flag survives internal restarts. See [deployment instructions](documentation/DEPLOY-WEBSERVER.md) for migration, recovery and rollback.

**Security:** Authentication is optional and disabled by default for compatibility. Without authentication, any client that can reach port 8000 can read photos, metadata and logs or control the frame. Configure `WEB_AUTH_ENABLED`, `WEB_AUTH_USERNAME`, `WEB_AUTH_PASSWORD_FILE`, `WEB_BIND_ADDRESS`, `WEB_ALLOWED_HOSTS` and optionally `WEB_PUBLIC_ORIGIN` as described in [web access security](documentation/WEB-ACCESS-SECURITY.md). Authentication uses HTTP Basic and requires TLS or an encrypted connection to protect credentials in transit. The only unauthenticated application endpoint when authentication is enabled is a constant `/health` liveness response. All command routes now require POST and `X-Frame-Command: 1`; browser requests with a foreign Origin or non-same-origin Fetch Metadata are rejected. Legacy GET controls return 405. The browser sends the required headers automatically; update external scripts as described in [web command security](documentation/WEB-COMMAND-SECURITY.md). Use it only on a trusted private network with firewall restrictions; do not forward port 8000 to the internet. Power controls additionally require `X-Frame-Power: confirmed`. These command headers and origin checks are not authentication or DNS-rebinding protection; configure the explicit Host allowlist separately. Do not grant unrestricted sudo access just to enable these controls. See [noninteractive shutdown and reboot](documentation/POWER-COMMAND-SECURITY.md) for exact sudoers rules and safe authorization checks. Keep the host-local deployment state directory owned by the frame user and inaccessible to group/other users (mode `0700`); the helper refuses unsafe state directories and symlinked metadata or backup blob directories. See [security audit](documentation/DEPLOYMENT-SECURITY-AUDIT.md) for remaining risks and local verification.

## Testing and development

Activate the virtual environment from the repository root before running these commands.

```bash
python -m pip install -r requirements-dev.txt
python -m coverage run -m unittest discover -s tests -v
python -m coverage report -m
python -m coverage html
(cd webserver && npm test)
```

Stop the running frame before HTTP integration tests so port 8000 is free. `(cd webserver && npm run coverage)` runs Node coverage (Node 22 recommended). `./picture-frame_test.bash` runs the broader suite, benchmarks, opens the HTML coverage report and launches the GUI; use the commands above for headless testing.

The Python and JavaScript test and coverage commands above passed in a fresh Ubuntu checkout during clean-install validation. An isolated GUI installation also displayed synthetic photos and listed all six test photos in the browser interface. Use the commands above to obtain current test counts and coverage percentages. Python CI requires 100% combined statement/branch coverage. JavaScript coverage requires 100% lines, branches and functions (Node.js 22); a regression fails the coverage command and CI job. Coverage is not a substitute for live hardware and browser testing.

## Project layout

| Path | Purpose |
| --- | --- |
| `start-picture-frame.bash` | Portable foreground launcher |
| `picture-frame.py` | Tkinter application and slideshow controller |
| `picturesDB5.py` | SQLite catalog and metadata scanner |
| `pictureframe/` | Display, configuration, diagnostics and transport helpers |
| `envconfigparser/` | Environment-aware typed INI parser |
| `openweather/`, `tkdialogs/`, `unbuflogger/` | Bundled reusable components |
| `webserver/` | Node/Express server, browser assets and JavaScript tests |
| `tests/` | Python regression tests |
| `benchmarks/` | Performance and resource stability benchmarks |

## Contributing

Use focused changes with regression tests. Run Python and JavaScript tests before opening a pull request on GitHub or merge request on GitLab. Report reproducible steps, relevant sanitized logs, and software versions when filing issues.

## Privacy and repository hygiene

Never commit real INI files, API keys, phone numbers, personal photos, catalogs, generated thumbnails or private logs. The supplied `.gitignore` excludes common local artifacts, but does not untrack previously committed files. Review tracked files and Git history before publishing; rotate any previously exposed credentials. Keep custom person-name normalization and deployment-specific rules in private configuration.

### Standalone benchmarks

Run from the repository root with the development dependencies installed:

```bash
python3 -m benchmarks.benchmark_frame
python3 -m benchmarks.benchmark_indexes
python3 -m benchmarks.benchmark_memory
python3 -m benchmarks.benchmark_stability --iterations 200
# On an already-current external web deployment (read-only):
python3 -m benchmarks.benchmark_deployment --dest "$HOME/PicturesWeb"
```

Benchmarks use synthetic data and temporary databases. The frame and stability
benchmarks reuse the test support loader. Benchmark code is excluded from
application coverage.


### Continuous integration

GitHub Actions (`.github/workflows/tests.yml`) and GitLab CI (`.gitlab-ci.yml`)
run headless Python 3.13 tests with a 100% combined statement/branch coverage
requirement, plus Node.js 22 tests with 100% line, branch and function coverage required in a separate job. GitLab's
existing security scanning templates remain enabled. Reports are available as
CI artifacts; no personal INI files or startup script are required. The JavaScript badge describes the enforced threshold, not a live measurement.

CI pins GitHub Actions by full commit SHA, disables persisted checkout credentials,
requires binary Python distributions and checks installed dependencies, and uses
lockfile-based npm installation without lifecycle scripts. The JavaScript job
also fails if the npm audit reports vulnerabilities or cannot complete. Python
package inventories accompany coverage reports. Python CI requires reviewed
SHA-256 wheel locks for the tests and the separately isolated vulnerability
scanner. Generate both locks before publishing CI changes; see
[CI dependency reproducibility](documentation/CI-DEPENDENCY-REPRODUCIBILITY.md)
and [CI supply-chain hardening](documentation/CI-SUPPLY-CHAIN.md).
Both Python CI jobs run `bash ci/verify_python.bash`, which invokes
`python -m coverage run -m ci.application_tests`.
The runner fetches Pushover v1.1.0 from a pinned GitHub commit, verifies its
SHA-256, and requires all four offline integration tests to be discovered,
with no skipped application tests. It does not install Pushover or send live
notifications. For offline verification, pass `--pushover-source /path/to/pushover.py`
with an exact copy of the pinned source. See
[CI Pushover integration](documentation/CI-PUSHOVER-8A.md).
Both Python CI jobs also enforce independent 100% statement/branch coverage
of the three CI tools, using `bash ci/coverage_tooling.bash` after installing
locked dependencies. Offline unit tests exercise command construction,
validation, failure handling and publication boundaries. Reports are saved to
`ci-reports/tooling/` without modifying application coverage data. See
[CI tooling coverage](documentation/CI-TOOLING-8B.md).
Both providers use `bash ci/verify_javascript.bash` for the locked npm install,
coverage and vulnerability audit. Python tooling and deployment tests require
nonempty, unskipped runs; JavaScript also rejects cancelled and todo tests.
Verification logs, package inventories and JavaScript audit reports are collected
under ignored `ci-reports/`. See [CI consistency audit](documentation/CI-AUDIT-8C.md).

CI also requires SHA-512 npm integrity entries and digest-pinned GitLab job
images. Run `python3 ci/supply_chain.py generate` to complete the initial
registry-verified migration, then `python3 ci/supply_chain.py check` before
publishing. See [CI artifact integrity](documentation/CI-ARTIFACT-INTEGRITY.md).

## License

Picture Frame is distributed under the MIT License; see [LICENSE](LICENSE). Third-party dependencies remain subject to their respective licenses.

### Fallback log storage

If a configured log's parent directory is missing, the frame and database use
`$XDG_STATE_HOME/picture-frame/` (default `~/.local/state/picture-frame/`).
The directory is private to the running user. Existing configured log paths
remain unchanged; old temporary logs are not automatically migrated.

<!-- DETECT-6:start -->
## Photo detection and recovery

Optional text-only filtering, face-centered zoom and bounded local detection scans
are configured in the example INIs. See [detection operations](documentation/DETECTION-OPERATIONS.md)
for settings, portable cache validation, recovery and deployment prerequisites.
The separately provisioned fleet runtime and private recovery state are not installed
by a repository checkout. See [detection release preparation](documentation/DETECT-6.md)
for earlier preparation evidence and [the candidate verification](documentation/DETECT-6b.md).
<!-- DETECT-6:end -->
