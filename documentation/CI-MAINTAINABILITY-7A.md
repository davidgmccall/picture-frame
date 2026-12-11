# CI Phase 7a — Image loading responsibility boundaries

Baseline: exact 199-file Phase 6e candidate (original audited archive plus verified corrective increments 6a–6d). Phase 6e on clevo reported `Display.openImage` complexity 24, grade D. This increment changes only `picture-frame.py` and `tests/test_display_navigation.py` plus this document. No dependency, configuration, public interface or warning-suppression changes.

## Refactoring

`openImage` remains the decorated entry point with its original outer exception handling, false-on-rejection result, and success status. The following private helpers separate responsibilities:

| Function | Estimated cyclomatic complexity | Responsibility |
|---|---:|---|
| openImage | 5 (was 24) | Metadata lookup, validation, orchestration, fatal error handling |
| _availableImageSignature | 6 | Lazy failed-image cache, stat, missing-file deletion guard, cache lookup |
| _acceptPreparedPicture | 4 | Replace/append display image and close rejected image |
| _publishPreparedWebPicture | 2 | Encode, close separately owned web image, replace file and send metadata |
| _loadPictureForDisplay | 9 | Single decode, brightness capture, resource lifetimes and web preparation |
| _updatePicturePresentation | 5 | Background, view timestamp, date label and collage progress |

Numbers use local AST decision counting (reproduces the earlier reported 24); Radon 6.0.1 confirmation is required on clevo. This is a responsibility split, not a reduction of overall conditional behavior. The helpers add statements and branch accounting; the full file's maintainability index need not improve. Tracebacks may contain the new helper names. The available-file signature is a stat tuple; None is the explicit rejection sentinel.

The two existing ExitStack scopes remain nested. For neutral brightness or no required export, the raw source closes before display resizing. A dimmed display retains the decoded source only until the separate neutral image is prepared; it closes before PNG encoding. Web resource cleanup still occurs immediately after encoding (including on error), before file replacement. A shared neutral display image is borrowed, not closed by web publication. Last-saved state and web metadata ordering, missing-root safeguards, failed-image cache, collage append/replace selection, nonessential background and date-label error handling all remain unchanged.

## Verification

Local Python 3.13.5, existing SourceMonitor dependency available through local test path. All 24 display navigation tests pass. Two new real Pillow regressions verify early raw-source release, borrowing the display image, separate dimmed web image closure before atomic replacement, correct published pixels and last-saved state. Both also pass against the unchanged Phase 6e production source, establishing they capture existing behavior. Initial fixture lacked required date metadata; corrected before final regression. Full app regression 485 tests, 481 pass, 4 optional Pushover skips, 3593 statements and 1012 branches, zero missed or partial, 100% coverage. Git diff --check passes. Actual Radon/Ruff/Bandit/Vulture are unavailable locally and must be verified on clevo; no live GUI, Raspberry Pi, Node regression or performance comparison run in this increment. Final locked-environment and credential audits still required against the eventual publication candidate.
