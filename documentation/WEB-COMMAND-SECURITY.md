# Web commands and upgrading to v2.0.0

## Upgrading from v1.x

1. Update the Python application and its bundled web files together. For an
   external `WEB_DIR`, follow the [deployment guide](DEPLOY-WEBSERVER.md).
2. Refresh open browser tabs to load the updated client.
3. Change external command requests from GET to POST and add the
   `X-Frame-Command: 1` header. Add `X-Frame-Power: confirmed` for shutdown
   and reboot. Keep selection parameters in the URL and URL-encode names.
   Read-only status, photo, log and asset requests still use GET or HEAD.
4. Test status and an ordinary navigation command on a trusted client.
   A 405 response indicates the old method. Check required headers and
   origin settings for a 403. If authentication is enabled, a 401 indicates
   missing or invalid credentials.

The command header and origin checks address browser request forgery.
Access to photos, logs and commands depends on the network boundary and
the optional [web access settings](WEB-ACCESS-SECURITY.md). Keep port 8000
on a trusted private network. Use an encrypted connection with HTTP Basic
authentication. For an HTTPS reverse proxy, configure the exact
`WEB_PUBLIC_ORIGIN` and preserve the expected Host authority.

## Current HTTP protocol

All commands: POST, `X-Frame-Command: 1`. If Origin is present it must exactly
match the request scheme and Host or the configured HTTPS public origin;
if Sec-Fetch-Site is present it must be
`same-origin`. Clients without those browser headers (e.g. curl) are allowed
with the command header. No CORS permissions are granted. Reboot and shutdown
additionally require `X-Frame-Power: confirmed` and browser confirmation.

| Routes | Parameters |
| --- | --- |
| `/stop`, `/start`, `/doNotShow`, `/show`, `/first`, `/previous`, `/next`, `/last`, `/r90`, `/rm90`, `/r180`, `/review`, `/restart`, `/noop` | None |
| `/import`, `/export` | None; forwarded as `/importDB`, `/exportDB` |
| `/selectGroup` | Exactly one `group` query parameter, Any, Other or an advertised group |
| `/selectPerson` | Exactly one `person` query parameter, an advertised person |
| `/reboot`, `/shutdown` | None; additional power confirmation header |

Command URLs are limited to 4096 characters. Invalid encoding, control
characters, duplicate/unknown parameters, unexpected query strings and
unadvertised selections are rejected with 400. Names are decoded once and
re-encoded before forwarding to Python; no raw query string is forwarded.
A stale browser selection may be rejected until the next poll. Request bodies
are not parsed; use the query parameters documented above. Non-POST methods
receive 405 with `Allow: POST`; missing headers and invalid origin metadata
receive 403. A successful command returns the existing state snapshot (not an
acknowledgment that Python has finished executing it).

Examples (replace localhost with the frame address when running on a trusted
client):

```bash
# Read status (no command executed)
curl --fail http://localhost:8000/curHash
# Navigate
curl --fail -X POST -H 'X-Frame-Command: 1' http://localhost:8000/next
# Select a group; use a URL-encoded name in the query
curl --fail -X POST -H 'X-Frame-Command: 1' 'http://localhost:8000/selectGroup?group=Any'
```

Do not test power commands against a live frame unless an actual power action
is intended. The isolated integration test captures the command pipe instead.

## HTTP response protections

All routes receive Cache-Control: no-store (including static assets so an
old browser script is not reused), Content-Security-Policy restricting
scripts and resources to the same origin, X-Frame-Options: DENY,
X-Content-Type-Options: nosniff, Referrer-Policy: no-referrer and
Cross-Origin-Resource-Policy: same-origin. Existing inline styles are permitted
by the style policy; inline scripts and plugins are not. Express identification
was already disabled. Cross-origin embedding of frame resources is no longer
supported. These headers do not encrypt HTTP or protect against a malicious
client on the same network. Logs, image metadata and photographs still need
an authorization boundary.

## Verification

The browser VM tests assert the method and headers for every command and
read-only polling. Handler tests exercise the production guards, header
middleware and canonical command pipe strings, including denied requests with
no pipe write. The existing isolated real Express test checks HTTP statuses,
headers, read-only routes, command forwarding and restart; it never contacts
the production port. The full native JS coverage gate remains unchanged.
The deployment manifest automatically updates changed frame.js/frameweb.js on
external-directory startup. No new npm dependency or INI option is required.

Both hosted providers ran the real Express integration with locked dependencies
and passed all 27 JavaScript tests at 100% line, branch and function coverage
on `1fa4313`. Verify the browser controls and deployed web server on each
Raspberry Pi as part of the release rollout.
