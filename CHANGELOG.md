# Changelog

Notable changes to Picture Frame are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and version numbers
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/davidgmccall/picture-frame/compare/v1.0.0...main
[1.0.0]: https://github.com/davidgmccall/picture-frame/releases/tag/v1.0.0
