# Phase 16j.5c — Automatic Picture-frame restart

## Changes

- Connect the independent `SourceWatch` callback to the existing `Display.restart` method, using the existing cooperative worker shutdown, database import join, web server termination and process replacement path.
- Disable the watcher before invoking the restart callback, so it cannot reschedule or issue a duplicate restart request even if the callback returns or raises.
- Log sorted settled filenames before requesting a restart. Keep observation-only operation available to callers that omit the callback.
- Add `--no-auto-restart` to the help text and skip constructing the watcher entirely when that option is supplied. Manual GUI/web restart and existing maintenance paths remain unchanged. `--nopushover` remains independent.
- Preserve the phase 16j.5b monitoring scope and five-second scan / ten-second settling intervals. No additional dependencies or JavaScript changes.

## Verification

The preceding phase passed 392 discovered Python tests (four optional Pushover integration skips), 3,281 statements and 900 branches at 100% coverage on Python 3.14.4, plus 21 JavaScript tests at 100% coverage.

The reconstructed phase 16j.5c checkout passed 396 discovered Python tests (four existing skips) on Python 3.13.5, with 3,297 statements and 902 branches fully covered. New tests exercise the cross-root settled restart callback, terminal callback failure, flag/default behavior, preservation of the interpreter/absolute entry point/arguments, and the existing restart guard when shutdown has already begun. Tests use mocks for process replacement and the real monitor in temporary directories. No live frame, database, network notification or system power command was used. JavaScript is unchanged; rerun its suite on the deployment host.

## Remaining safety work

This increment connects the existing restart path; it does not yet validate syntax or configuration before restarting, monitor editable dependencies, or strengthen the existing best-effort cleanup into a strict restart gate. A settled edit can still contain an invalid program or configuration. Stop the running frame before applying incremental updates, or start it with `--no-auto-restart` during development until the next safety increment is applied. A live process replacement test remains planned. Metadata-only detection cannot guarantee detection of every rapid same-size change or that all updates have completed.
