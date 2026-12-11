# Phase 30l — Final regression and security audit

Reconstructed phase 30c.1 plus patches 30d.1, 30e, 30f, 30f.1, 30g, 30h, 30i, 30j and 30k. No production changes in this phase. Local upgraded npm manifests are not available; tests used the original installed Express 4.18.2. Run npm audit locally; no claim of zero vulnerabilities.

## Regression

Python: 324 tests, 4.146 s, 2946 statements and 790 branches, zero misses or partial branches. HTML coverage generated. Node 22.16.0: 5 tests, 0.555 s, server coverage 100% lines, 94.19% branches, 92.86% functions. Browser syntax and both Bash scripts checked. Browser runtime, physical display and full interactive test script not exercised.

## Security and reliability findings

- Static serving restricted to browser assets and icon directories; server source and dependency manifests not exposed by the static routes.
- Commands remain unauthenticated GET requests; cross-site requests may trigger actions. Bind/firewall to trusted network only; do not expose to internet. Consider authenticated POST commands with CSRF protection.
- /log and /curImage expose potentially private information without authentication. Review log access and network boundary.
- Remote reboot/shutdown not registered; restart remains exposed.
- Browser uses textContent for dynamic labels; Bootstrap 3.3.7 and 4.4.1 CSS both remain external, with no integrity attribute on 3.3.7. Consider local CSS and removing duplicate framework.
- Browser fetch queue lacks timeout; a stalled request can block subsequent commands. Add bounded requests and recovery tests.
- Python pipe reads buffer complete lines, but no size limit; writes remain synchronous. Node stdout backpressure is not handled. Consider bounded buffers and explicit acknowledgments.
- State validation checks types but not semantic ranges. Command response is a snapshot, not an acknowledgment of Python execution.
- Integration tests use fixed port 8000; stop application before tests. Consider ephemeral test ports.
- Browser coverage not measured; add DOM/browser regression tests before more UI changes.

## Performance and memory
Raw SQLite connection + select 1: 0.023 ms median (20 runs)
Application connection + select 1 (no backup/import): 0.107 ms median (20 runs)
Public anniversary query: 1.035 ms median (20 runs)
Public regular selection query (all rows): 56.216 ms median (20 runs)
Public regular selection query (one row): 1.620 ms median (20 runs)
Anniversary query plan: [(4, 0, 0, 'SEARCH pictures USING INDEX pictures_anniversary_idx (month=? AND day=?)')]
Resize 4000x3000 to 1920x1440: 144.700 ms median (20 runs)
Background color 4000x3000: 0.277 ms median (20 runs)
JPEG load + brightness + RGBA: 71.285 ms median (20 runs)
Timestamp conversion (20000 standard values): reference 75.621 ms, optimized 20.088 ms (3.76x, 7 paired runs)
Opaque RGBA resize (including pixel extraction): reference 138.785 ms, optimized 136.319 ms (1.02x, 7 paired runs)
RGB brightness (including pixel extraction): reference 53.362 ms, optimized 46.727 ms (1.14x, 7 paired runs)
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      139.5        0.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.5       54.1
resize                139.4      218.1       78.7
collage-4             139.4      344.4      205.0
collage-5             139.4      392.9      253.5
    Cycles      RSS MiB      FDs  Threads
         0       105.36        4       10
        50       105.39        4       10
       100       105.39        4       10
       150       105.40        4       10
       200       105.40        4       10
Net RSS change: +0.04 MiB; FD change: +0
Peak sampled RSS growth: +0.04 MiB; peak FD growth: +0; peak thread growth: +0

## Recommended next phase

Phase 31: browser regression tests, bounded request/pipe handling, dependency audit with actual local manifests, then security boundary decisions. Preserve animation smoothness and existing local workflows.
