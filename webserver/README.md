# Picture-frame web server

The Node server, browser interface, assets, npm manifest and lockfile are
included here. Install dependencies with `npm ci` in this directory.
The Python transport remains in `pictureframe/web_server.py`.

Set `WEB_DIR` in the existing picture-frame.ini to the absolute path of this
directory, including the trailing slash. Keep the existing WAIT_SECS, LOG_FILE,
WEBSERVER_LOG_FILE and DEBUG settings; the log directory must exist and be writable.
Python starts `node frameweb.js` and publishes thumbnails in WEB_DIR.
The root route serves frame.html rather than the missing index.html.

The server exposes control and log endpoints without authentication by default.
Optional Basic authentication, an IP bind address and an exact Host allowlist
are documented in [web access security](../documentation/WEB-ACCESS-SECURITY.md).
Use TLS or an encrypted connection when authenticating; do not expose port
8000 to the internet. All commands now require POST and
`X-Frame-Command: 1`; power controls also require `X-Frame-Power: confirmed`.
See [current web command security](../documentation/WEB-COMMAND-SECURITY.md)
for the current protocol and migration instructions. The phase notes below
are historical and do not override the current protocol. Review the remaining network and deployment risks before broader deployment.
The npm test script uses the native Node test runner. Initial integration smoke tests used the
original supplied node_modules, not a fresh npm ci installation.

Phase 30c: use Node 18.2 or newer (Node 22 recommended). WEB_DIR is a literal
path. Daily logging supports <DATE> in the filename and retains three matching
files. Run `npm test` for the native logger regression test.

Phase 30f configuration: static assets resolve relative to frameweb.js, not
process.cwd(). WEB_DIR defaults to the script directory; relative WEB_DIR
values resolve against that directory in Node. For Python integration continue
using an absolute WEB_DIR with a trailing slash. Relative log paths resolve
against WEB_DIR. WEBSERVER_LOG_FILE defaults to webserver.log there; LOG_FILE
is optional for standalone operation. WAIT_SECS defaults to zero and must be
finite and nonnegative. The port remains
8000. Run npm test with port 8000 free; the tests now include configuration
validation and server startup from a different working directory.

Phase 30f.1: obsolete camera routes and configuration removed. Run
`npm uninstall express-http-proxy` to update the locally installed manifest
and lockfile while preserving the installed Express version.

Phase 30g: only frame.html, frame.css, frame.js and the icons/favicon
asset directories are served statically. Thumbnail and log responses use
explicit file routes with no-store and generic error messages. HEAD requests
cannot enqueue commands. Import/export routes translate to the Python command
names; /noop is supported. Reboot and shutdown were disabled in Phase 30g and restored in Phase 31g.2. GET controls and /log still require a
trusted network; this is not an authentication or CSRF protection mechanism.

Phase 30i: run `./coverage.bash` with Node 22 or newer and port 8000
free. Native coverage includes the server subprocess and server-side modules,
not browser execution, tests or dependencies. No additional npm packages are
needed. The integration test exercises stdin restart/shutdown and state updates;
logger tests cover plain files and filesystem failures.

Phase 30k: the root picture-frame_test.bash runs JavaScript coverage after
Python coverage and before benchmarks and application launch. Stop the running
frame first to free port 8000. A JavaScript test failure stops the script.
Use ./coverage.bash for standalone JavaScript coverage.

### Browser regression tests

`npm test` and `./coverage.bash` include `tests/browser.test.js`, which runs
`frame.js` in a Node VM with simulated DOM, fetch and timers. This tests
browser control logic without launching a GUI or adding npm dependencies.
It does not validate real browser layout, event propagation or network behavior.

Phase 31b: frame.html loads only Bootstrap 3.3.7, followed by frame.css.
The redundant Bootstrap 4.4.1 stylesheet was removed. The remaining CDN
stylesheet is still an external dependency. The browser regression suite
checks stylesheet count and order; visual layout requires a real browser check.

Phase 31c: the remaining Bootstrap CDN stylesheet is removed. Local frame.css
provides button groups, button states, typography and responsive container
sizing. No external stylesheet or script is required by frame.html. The VM
regression checks local asset references and style contracts, not rendered
layout; refresh the page and check the appearance in a real browser.

Phase 31c.1: restore automatic horizontal margins on the responsive image
container, overriding the generic div margin rule.

Phase 31d: consolidate shared overlay declarations and container rules,
remove unused xsmall and btn-group-lg styling references, and simplify
spinner declarations. Preserve the existing static horizontal position of
left overlays (the invalid leftt property previously had no effect), image
centering, responsive breakpoints and button behavior.

Phase 31e: label icon-only controls and control groups, add image alternative
text and loading status semantics, close the body explicitly, and use valid
block containers for dynamically generated filter rows while retaining their
inline layout. Existing control IDs and JavaScript behavior are unchanged.
Static markup checks do not replace real-browser accessibility testing.

Phase 31f: consolidate filter list updates and image completion handlers,
remove browser bindings for absent import/export controls (server routes
are unchanged), and test that unchanged filter lists retain their DOM nodes
while selections refresh. Polling and command serialization are unchanged.

### Phase 31g — Browser regression coverage

Added deterministic tests for serialized polling and navigation, failed-poll recovery, hash-driven image refresh, loading timeout replacement and dismissal, and control state transitions. The DOM harness uses deferred fetch responses and counts image source writes. No production files changed. Run `node --test tests/browser.test.js` from the webserver directory.

Phase 31g.2: restored reboot/shutdown buttons for trusted home networks.
Both require browser confirmation and POST with X-Frame-Power: confirmed.
Cross-origin requests with a mismatched Origin are rejected. This is not
authentication; do not expose port 8000 to the internet. Power commands are
forwarded to Python using the existing stdout command protocol.

### Phase 31h — Dependency and asset audit

Express remains the sole direct runtime dependency; no manifest or lockfile
changes are needed. Fix manifest and browserconfig icon URLs to resolve within
the favicon directory, and use a single startup timestamp for uptime reporting.
The asset regression checks local HTML, manifest and browserconfig references
and direct dependency consistency. Retain existing icon variants, artwork and
legacy import/export routes because external consumers may still use them.
No changes to power controls, navigation, polling or busy animation.
This is a local dependency audit, not a current vulnerability scan.
