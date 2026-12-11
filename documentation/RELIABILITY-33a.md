# Phase 33a — Shutdown dispatch boundary

Reject GUI dispatch when shutdown has already begun, including main-thread and asynchronous requests. Previously main-thread callbacks could still execute and worker callbacks could be queued after shutdown. Existing queued synchronous requests still observe shutdown and return without executing. This is an entry guard, not an atomic cancellation guarantee for callbacks already in flight.

Audit: image selection publishes under varLock; shutdown sets wake events under that lock; web health checks use a nonblocking single-flight lock; database import workers are tracked under a separate lock and joined outside it. Retain these mechanisms. Blocking database operations and pipe writes remain candidates for later review; no new locks introduced.

Baseline: 327 tests, 2944 statements, 790 branches, 100% coverage. Updated: 329 tests, 2946 statements, 792 branches, 100% coverage (see coverage run). No hardware or webserver integration tests run.
