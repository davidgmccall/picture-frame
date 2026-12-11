# Deployment increment — runtime asset filtering and source restart

## Policy

Use one shared suffix allowlist for deployment and the bundled source watcher.
The two required asset roots are `icons` and `favicon`. Copy lowercase runtime
image formats and JSON/XML metadata only, including nested runtime files. Do
not copy editable artwork, hidden entries, generated/development directories,
or nested directories with no runtime assets. The destination inventory remains
unfiltered: this is essential to identify previously managed obsolete files
and to refuse unknown or independently modified destination content.

An existing manifest-owned `favicon/favicon.xcf` is removed on apply only when
its checksum matches the recorded version; the normal transaction backup
retains its prior contents. Repository artwork is not deleted. An unknown
regular file, even one with an excluded suffix, is not removed automatically.

The pinned Source Monitor 1.0.0 accepts recursive suffix tuples. The bundled
webserver monitor now uses the shared scope; external deployed asset trees
remain unwatched recursively. Binary changes are readable without UTF-8
conversion, JSON changes must parse as objects, and removal of individual
assets is allowed. If a missing file exposes a missing or symlinked required
asset root, validation defers restart. The existing polling and settle times,
restart path, flags, and deployment journal are unchanged. The watcher remains
metadata-based and ignores new symlinks/special files; the deployment helper
still checks source safety. No npm or network dependency installation is added.

## Tests

The shell integration suite covers filtering nested artwork, hidden and test
entries; removal of previously manifest-owned artwork; preservation/refusal
of unknown artwork; and the existing migration, rollback, concurrency,
interruption and startup scenarios. Three new watcher tests cover ignored
artwork, binary modification, added JSON, removal of the last nested asset,
missing/symlinked asset root recovery and invalid JSON deferral. See
`DEPLOY-WEBSERVER.md` for operating instructions.

The full pinned wheel could not be downloaded in the isolated environment
(DNS unavailable). Watcher tests used the monitor implementation retrieved
from the repository's v1.0.0 tag, placed in an isolated temporary import path;
this is not a verification of the released wheel or a replacement dependency.
All 25 source-watcher tests passed, with 171 statements and 68 branches
covered across the watcher and shared policy. The full headless application
suite passed 450 discovered tests (four existing optional skips), with 3,509
statements and 988 branches covered (100%) under an explicit application-file
include filter. The shell integration suite passed using Node 22.16.0.
The installed-wheel coverage gate and JavaScript regression remain local
verification steps. Standalone deployment-helper coverage
and its inclusion in the 100% gate remain separate follow-up work. No live
production installation or Raspberry Pi restart was performed here.
