# Optional web access protection

## Compatibility and configuration

All six options are optional; existing private INI files need no changes.
Use the `[DEFAULT]` section or host-specific overrides. Explicit blank values
clear previous settings; use `False` to disable authentication. Configuration
is applied before the child starts, including after exec-based restarts.

| Option | Default | Meaning |
| --- | --- | --- |
| `WEB_AUTH_ENABLED` | `False` | `True` or `False`; require HTTP Basic authentication |
| `WEB_AUTH_USERNAME` | blank | Printable ASCII username, no spaces or colon |
| `WEB_AUTH_PASSWORD_FILE` | blank | Absolute path to a private password file |
| `WEB_BIND_ADDRESS` | blank | IPv4 or IPv6 literal; blank preserves the previous default listener |
| `WEB_ALLOWED_HOSTS` | blank | Comma-separated exact HTTP Host authorities; blank disables this check |
| `WEB_PUBLIC_ORIGIN` | blank | Exact HTTPS origin of a trusted reverse proxy, if used |

The port remains 8000. Set `WEB_BIND_ADDRESS = 127.0.0.1` for local-only
access and a reverse proxy or SSH tunnel. Binding to a specific LAN IP
requires that address to be configured on the machine before startup.
Host validation checks the actual Host header, not forwarded headers. Include
every browser authority you use, with `:8000` for direct access. For example,
`WEB_ALLOWED_HOSTS = localhost:8000,127.0.0.1:8000,framepi5.local:8000`.
If accessing by LAN IP, add the actual IP and port. A hostname is not an IP
access control; arbitrary network clients can set a Host header. The allowlist
mitigates DNS rebinding when configured, not direct client impersonation.

## Password setup (on each host)

Choose a new, unique password for this purpose. Keep the credential outside
the repository, deployed web directory, and any shared/synchronized tree.
The following Linux example generates a random password without displaying it:

```bash
install -d -m 700 "$HOME/.config/picture-frame"
(umask 077; set -o noclobber; openssl rand -hex 32 > "$HOME/.config/picture-frame/web-password")
chmod 600 "$HOME/.config/picture-frame/web-password"
```

The file must be a regular file, owned by the running user, with no group or
other permissions and only one hard link. The final component must not be a
symlink. Keep its parent directories private and trusted. The file contains a
single 16-256 printable ASCII character password, optionally ending in LF or
CRLF. The credential is read once when Node starts; only a fixed-size digest of
the combined username and password is retained for constant-time comparisons.
Restart the Python application to apply a changed credential or settings.
Do not put passwords in INI files, shell arguments, environment variables,
Git, logs, or pasted chat transcripts. The password file is plaintext at rest.

Example private INI settings for an SSH tunnel or same-host browser:

```ini
WEB_AUTH_ENABLED = True
WEB_AUTH_USERNAME = viewer
WEB_AUTH_PASSWORD_FILE = ${HOME}/.config/picture-frame/web-password
WEB_BIND_ADDRESS = 127.0.0.1
WEB_ALLOWED_HOSTS = localhost:8000,127.0.0.1:8000
WEB_PUBLIC_ORIGIN =
```

Use a password manager or read the generated password privately when prompted
by the browser. Basic authentication provides no encryption; do not use it
over untrusted plaintext HTTP. For remote access, use an SSH tunnel or an
HTTPS reverse proxy bound to a private network. A reverse proxy must preserve
the public Host header and set up TLS itself; e.g. set
`WEB_PUBLIC_ORIGIN = https://frame.example` and allow `frame.example` in
`WEB_ALLOWED_HOSTS`. The backend does not trust forwarded Host or Proto.
The exact HTTPS origin is accepted for POST commands on that Host only.
Do not expose the plaintext backend publicly. No TLS termination, account
management, rate limiting, lockout or session/logout mechanism is provided.
Browser Basic credentials may remain cached until the browser session closes.

## Request handling and health

When enabled, authentication runs before every photo, log, state, command,
HTML, stylesheet, script and static asset route. A missing or incorrect Basic
credential receives 401 with a browser challenge. A disallowed Host receives
403 before authentication. Existing POST-only command, origin, header and
power confirmation requirements remain in effect. All responses retain the
security headers and no-store policy.

`GET /health` returns only `picture-frame healthy`. It requires no credentials
and reveals no application state. The internal health probe uses the configured
bind IP (loopback for wildcard listeners), ignores proxy environment variables,
and does not follow redirects. Its exact Host authority is implicitly allowed
for this route only, even when the allowlist is set. The endpoint is not proof
that the GUI, image rendering or sensors work.

Invalid configured access settings cause a preflight failure before Python
starts the Node child. The deployment helper itself continues to validate the
source with neutral configuration; the runtime preflight checks the deployed
configuration. Do not use `--no-deploy` to launch an older or mismatched
webserver: this phase changes the health endpoint and requires matching Python
and JavaScript. Normal automatic deployment is the supported upgrade path.
When reverting, restore both the Python code and matching web assets together.

## Verification

Run the existing full regression suite. Unit tests exercise private credential
validation, Host matching, health checks and access middleware. The real HTTP
integration test uses a disposable loopback listener and fixture password, never
port 8000 or actual frame controls. After starting the configured frame, check
`GET /health` (200), protected routes without a credential (401), a disallowed
Host (403) and valid authenticated access (200). The browser should prompt for
credentials, then continue to use normal controls. `curl --user viewer` prompts
for a password instead of embedding it in an argument. Never test live power
commands solely for authentication verification.

This increment adds no npm dependencies. It is not a guarantee against every
network attack; keep firewalls, encrypted transport and least-privilege operation.
