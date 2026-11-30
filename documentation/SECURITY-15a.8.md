# Phase 15a.8 — HTTP and HTTPS security

Remove the unnecessary certificate verification override from the localhost HTTP health check. Weather and icon retrieval now use the existing requests dependency with default certificate verification, fixed HTTPS endpoints, ten-second timeouts, no redirects, and HTTP 200 required. Icon identifiers must match two ASCII digits followed by d or n. Query values remain URL encoded. Responses are closed using context managers.

Redirects are deliberately rejected rather than followed; an upstream endpoint migration may require updating the fixed URL. The local health check remains HTTP. No security rules are suppressed.

Regression: Python 3.13.5, 375 tests passed, 3194 statements and 874 branches, 100% coverage, including simulated Pushover integration. Weather HTTP requests were mocked. Live weather endpoints, hardware and Bandit results were not verified in this environment.
