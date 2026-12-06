# Deployment and application security audit

This document records an earlier deployment review. See the [v2.0.0 upgrade
guide](WEB-COMMAND-SECURITY.md), [current web access settings](WEB-ACCESS-SECURITY.md)
and [Semgrep review](SEMGREP-REVIEW-2.0.0.md) for the release candidate.

## Scope and status

Source review of the reconstructed startup-performance increment: deployment wrapper and helper, backup retention, Python application/DB command dispatch, HTTP routes and browser code, weather and exception handling, source monitoring, package manifests, CI definitions and repository exclusion rules. This is not a penetration test or a completed vulnerability/history scan. The working Git repository is a reconstruction, not the user's complete history. No credentials, private INIs, logs, live databases or host-specific configuration are included in this increment.

## Fixed in this increment

- Deployment state must be a real directory owned by the invoking UID with no group/other permissions. New state continues to use mode 0700. Existing unsafe state fails closed, including during dry run and inventory. No automatic chmod of an unexpected path. Check the actual directory before correcting permissions on a host.
- A dangling manifest or journal symlink is no longer treated as absent. Metadata loading rejects it without mutating deployed files. Rollback and recovery reject a missing or symlinked backup `blobs` directory. These checks complement, not replace, the existing file checksums, transaction journal and destination conflict checks.
- The OpenWeather request URL contains an API key. Requests connection and HTTP errors may include that URL. The weather client now raises a sanitized error with the exception class and suppresses the original exception chain in ordinary traceback logging. Tests exercise a connection exception and a real HTTP 401 response with a synthetic key. This is not a general-purpose secret filter; SDK errors, verbose HTTP logging and other diagnostics need independent review.
- GitLab's Python test image installed Node.js but not npm. Add npm to the apt dependencies so the offline installation integration tests can run. This is a CI correctness fix, not proof of remote pipeline success.

## Findings remaining before release

| Priority | Area | Finding / recommended action |
| --- | --- | --- |
| High if reachable by untrusted clients | Webserver authorization | `app.listen(8000)` does not restrict the bind address; no authentication protects photos, people metadata, logs or command routes. Firewall the port to trusted clients; never port-forward it. For access beyond a trusted network use an authenticated TLS proxy or authenticated application and prevent bypass of the proxy. |
| High | Browser command forgery | Legacy GET routes mutate state; a cross-site request can trigger a command without reading its response. Power POST checks a fixed header and Origin, not identity. Move all mutations to POST with a mandatory non-simple header and same-origin checks, reject cross-site framing, and consider host validation to mitigate DNS rebinding. Update any external clients deliberately. No API changes in this increment. |
| Medium | Log and image privacy | `/log` serves the configured application log and `/curImage` serves the current photograph. The state endpoint discloses people/group names. Review whether these routes should require authentication and whether logs should omit more sensitive context. The weather exception fix does not retroactively remove old secrets. |
| Medium | Local trust boundary | The wrapper lock, source tree, parent directories, executable search path, npm configuration, and runtime directories must be trusted. Source monitoring restarts executable code; syntax checks are not a sandbox or a signature check. The state-directory guard checks the final component, not every ancestor. Existing transaction checks mitigate common filesystem conflicts, but do not provide protection against a malicious same-UID process, concurrent uncooperative writer, or arbitrary power-loss durability. |
| Medium | Dependencies | Express is pinned and a lockfile is used; host-local npm runs with `--ignore-scripts`. Python core dependencies are partly unpinned. Run current pip-audit against the actual runtime environment and npm audit against the current lockfile (all and production-only); verify optional hardware/messaging dependencies on relevant hosts. |
| Medium | CI supply chain | GitHub Actions uses major-version action tags with read-only contents permissions; GitLab uses floating container tags. Consider verified full commit SHA pins and image digests with a deliberate update policy. Review actual CI variables, protected branches and permissions in both services. |
| Medium | Repository history | `.gitignore` excludes local INIs, backups and databases, but ignored files can still be tracked. Review the actual Git index, untracked public candidates and all history. The existing exact Gitleaks exceptions require prior review; see SECURITY-15a.13.md. Do not add blanket ignores. |
| Medium | Power controls | Python invokes fixed absolute sudo reboot/shutdown commands, not a shell assembled from request input. Restrict permitted sudo commands to the actual required operations, and audit the host's sudo policy. |

## Existing protections reviewed

The Python web dispatcher maps known command names to fixed methods; group/person inputs use parsed query strings. Reviewed DB selection and update paths use bound parameters. Browser choices and metadata are rendered with textContent rather than HTML interpolation. Node serves explicit top-level routes and the two asset directories rather than exposing the entire runtime root. Power routes are POST-only, with a confirmation header. Deployment uses argument vectors, source/destination separation, full content hashing, symlink-aware managed entries, private staging and pending journals. Source monitor validates changed files before restart; configuration diagnostic values use a credential-key redaction filter. These protections are not equivalent to network authentication or a complete security proof.

## Local verification and release gate

Use the actual Python interpreter on each host. Run `python3 -m pip check`, current `pip-audit` (audit the installed runtime, not the audit-tool virtual environment), `npm audit` and `npm audit --omit=dev` in `webserver/`, and `gitleaks git --redact=100 --no-banner --log-opts="--all" .` in the original repository. Run a source scan on the files intended for publication and review the staged/ignored file list before pushing. Run Bandit against production Python paths. Investigate findings rather than suppressing them. Use `stat` on the deployment state directory, `ss -ltn` to inspect exposed listeners, and review firewall and sudo configuration locally. Do not share unredacted logs, configuration or credentials.

The npm registry was unreachable in the build environment (`EAI_AGAIN`); no current vulnerability verdict is available here. Gitleaks, Bandit, pip-audit, real Git history and host firewall/sudo state are not available for this verification. Local tests and scan results are required before marking the audit green. Full application and deployment coverage gates remain unchanged.
