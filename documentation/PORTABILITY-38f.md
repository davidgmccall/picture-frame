# Phase 38f — Continuous integration

Added GitHub Actions and extended GitLab CI without removing existing SAST or
secret detection templates. Python jobs use Python 3.13, install core and dev
requirements and run headless unittest discovery with branch coverage. HTML
and Cobertura XML reports are generated before enforcing 100% coverage.
JavaScript jobs use Node 22, npm ci and npm run coverage, preserving failures
through pipefail and retaining the textual coverage report.

Local verification in a disposable copy without personal INIs or DISPLAY:
360 tests passed in 4.542 seconds; 3143 statements and 848 branches, none
missing. HTML/XML generation and YAML parsing succeeded. Hosted pipelines,
fresh dependency installation and Express integration were not verified here.
GitLab Python job uses distribution Node for the subprocess fixture; its
JavaScript job uses Node 22. Personal launcher and production code unchanged.
