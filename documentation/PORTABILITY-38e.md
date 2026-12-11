# Phase 38e — Repository cleanup audit

Ignore the two local source snapshots `pictures-frame.tar.gz` and `webserver.tar.gz` using root-anchored patterns. Neither archive is referenced by the inspected Python, JavaScript, HTML, CSS, shell or Markdown files. No files are deleted. Existing ignore rules cover Python bytecode, coverage and Ruff caches. Personal launcher and INI files are unchanged.

Retain the web icons: HTML references PNG icons, the manifest references Android icons, and Express exposes the icons and favicon directories. Retain SVG and XCF source assets pending a separate decision. No production module removal is proposed.

Validation: `python -m coverage run -m unittest discover -s tests` passed 360 tests in 4.835 seconds; `python -m coverage report` reported 3143 statements and 848 branches, zero missed statements or branches. No production code changed. Ruff is unavailable, so an exhaustive unused-import lint audit was not performed. The working copy has no Git metadata; tracking status cannot be verified. JavaScript and live GUI tests were not rerun.
