# CI maintainability phase 7f.4b — Deployment dependency management

Baseline: exact 204-file Phase 7f.4a candidate. The new candidate has 205 files.

## Scope and invariants

Move the six Node/npm functions (`node_environment`, `validate_source`,
`dependency_key`, `validate_dependencies`, `install_dependencies`,
`dependencies_current`) and the dependency marker constant into
`pictureframe/deployment_dependencies.py`. All six function ASTs are identical
before and after extraction; `DeploymentError` and the filesystem primitives
still come from the existing filesystem module. The deployment facade retains
its five imported operation names, `_prepare_dependencies`, ownership checks,
ExitStack staging lifetime, snapshot comparisons, backups, pending journal,
rollback and recovery. No package or lockfile changes, no new external
requirements and no npm command changes. Node and npm still receive an
inherited environment minus NODE_OPTIONS and NODE_PATH. The marker format,
key, staged input validation, resolution containment and installed Express
version checks are unchanged. Private helper access (`node_environment`,
`DEPENDENCY_MARKER`, `digest` and `subprocess`) is no longer through the
entry-point namespace; tests patch the module that owns each implementation.

The source watcher treats observed removal of the new module as a required-file
failure. The shell integration fixture copies the module into the isolated
project. Independent coverage now includes the entry point and both deployment
modules; package-level coverage includes both extracted modules, so subtract
those overlapping modules when combining the two reports. There are no new
coverage exclusions.

## Verification

Local Python 3.13.5: 19 independent deployment tests passed, 496 statements
and 174 branches covered 100% (entry 334/130, filesystem 111/38, dependencies
51/6). Five bytecode-isolation tests passed. The full offline deployment shell
integration passed with status 0, including real offline npm installation,
dependency changes, interrupted recovery, retention, rollback, SIGKILL and
launcher/automatic deployment. New test checks marker absence on failed Express
validation, exact npm arguments, working directory and sanitized environment.
Existing failure test additionally checks unchanged manifest/backups and
absence of leftover npm staging. All six moved function ASTs match the baseline.

Three paired dry-run and no-op apply comparisons passed: identical output,
bytes, modes, mtimes and state, no new backups. Median dry run 801.925 ->
772.418 ms (-3.68%); apply 814.110 -> 822.544 ms (+1.04%). Timing is advisory
and measures unchanged deployments, not full production dependency installation.

Full application regression is NOT locally verified: the pinned
`dgm-source-monitor` package is unavailable in this environment; attempting the
full suite before the final assertion additions yielded 510 discovered test
entries (316 passed, 4 skipped, 190 import errors caused by missing source_monitor,
including the failed source-watch discovery entry). No replacement/mock package
was introduced. A clean target run should discover 547 tests (545 + two).
Ruff/Radon and source-watch/full coverage remain mandatory on clevo, as do five
paired deployment rounds and complete shell integration. Preflight explicitly
imports SourceMonitor before altering the repository. No live frame, actual
production npm tree or power-loss durability is tested by these fixtures.

## Deferred post-release features (after phase 10)

The user requested additional transitions and collage layouts, more reliable
image orientation (reported metadata correctness roughly half the time),
text-only-image exclusion and face-centered zooming. Recommended sequence:
orientation correctness and a representative manually labeled evaluation set;
local optional image analysis with confidence scores and manual overrides;
face detection (bounding boxes, not identity); text-only review/filtering
(non-destructive, reversible); face-centered zoom and pan; adaptive collage
layouts; additional transitions; performance/memory/regression and release.
Prefer one reusable cached reduced-resolution analysis per source revision,
background workers instead of GUI-thread inference, conservative fallback
for ambiguous cases, and optional offline dependencies that work on Pi.
Do not change these image policies in the current CI maintenance increment.
