# Phase 21 — Resource lifecycle audit

Baseline: Phase 20j. Static source review and headless regression; no production code changes. 241 tests passed in 2.448 seconds; coverage 98% (2838 statements, 30 missed; 792 branches, 33 partial).

## Findings and priorities

1. **High — hidden Tk widgets accumulate (21b, prioritize first).** `picture-frame.py:addShowingDayYear` and the status-panel removal paths around lines 1641–1649 call `forget()` and discard Python attributes. Tk geometry-manager forget unmaps widgets but does not destroy them; the parent retains children. Repeated text/status panels can therefore accumulate. Destroy the owning frame and clear both attributes; test repeated creation/removal and real Tk child counts where a display is available.
2. **Medium — Pillow temporary image ownership (21a).** `pictureframe/image_processing.py:load_picture`, `save_web_picture`, `background_color`, `save_mms_picture` create temporary images without explicit close. Source files already use context managers. Normal reference release is not evidence of a leak; use explicit cleanup for owned temporaries, including failure paths. Never close borrowed input or an image aliased by `original` and `resized` in `currentImages`. `resize_for_display` may return its input. Measure before/after and test input usability.
3. **Medium — canvas churn (21b).** `createCanvasImages` recreates canvas items and PhotoImage references, swallowing deletion errors. Consider reusing existing items via coords/itemconfigure, with careful anchor and stacking-order tests for collages. `image_transitions.transition` retains a PhotoImage until paint removes `idToDelete`; test failure and cancellation paths. No confirmed unbounded canvas growth on successful paths.
4. **Medium — child process and pipes (21c).** `pictureframe/web_server.py:start_server` opens three pipes; `application_lifecycle.terminate_server` only calls terminate, without wait or explicit pipe close. Audit startup failure and shutdown, use bounded wait and kill fallback, avoid races with active web workers. Check whether restart paths replace processes. HTTP health and weather responses already use context managers.
5. **Medium — messaging clients (21c).** `pictureframe/picture_messaging.py:send_picture` creates SDK clients on each send, including two ClickSend ApiClient instances on the ClickSend path. Verify installed SDK lifecycle APIs before adding cleanup; reuse a client within one call if supported. No live provider requests during tests.
6. **Low/medium — SQLite (21d).** `picturesDB5.py` already closes connections and select cursors via context managers; backup uses closing and temporary directory. `commit` uses implicit cursors returned by connection execute/executemany; audit explicit closure and exception preservation. `update_import_dbs` starts an untracked daemon per invocation; assess concurrency and cancellation under repeated updates.
7. **Medium — long-running validation (21e).** Add repeated image/collage and status-panel cycles; track RSS, Python allocations, open file descriptors and Tk child/image counts where available. RSS alone is not proof of a leak because allocators retain memory. Use warmup and bounded tests; real GUI/hardware soak remains separate.
8. **Low — exception cleanup and logging (21f).** Review swallowed canvas deletion errors and `unbuflogger/logger.py` handler ownership if logger instances are recreated. Avoid changing normal logging behavior without evidence.

## Sequence

21a Pillow ownership; 21b Tk status panels and canvas lifecycle (confirmed widget retention is highest priority); 21c network and subprocess cleanup; 21d SQLite lifecycle; 21e repeated-cycle resource tests; 21f exception/logging review; 21g coverage; 21h final regression and benchmarks.

No live GUI, hardware, network or long-duration soak was performed. Findings other than the widget ownership issue are potential improvements, not measured leaks. Existing test script unchanged.
