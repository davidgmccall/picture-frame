# Phase 15a.13 — Historical credential remediation

The user supplied a grouped Gitleaks history report identifying three distinct values across picture-frame and Holiday Display: one synthetic messaging test fixture and two Pushover application tokens. The user subsequently confirmed credential revocation for both application tokens. This is owner confirmation, not an independent provider-side verification. No credential values are recorded here.

## Reviewed historical findings

| Commit | File | Line | Resolution |
| --- | --- | ---: | --- |
| `dcfd77204ee9f3a91936bb0e3382f7a57077933f` | `tests/test_picture_messaging.py` | 16 | Synthetic messaging test fixture (group 2) |
| `dcfd77204ee9f3a91936bb0e3382f7a57077933f` | `tests/test_frame_remaining.py` | 72 | Synthetic messaging test fixture (group 2) |
| `dcfd77204ee9f3a91936bb0e3382f7a57077933f` | `picturesDB5.py` | 96 | Revoked Pushover application token (group 3) |

The root `.gitleaksignore` contains only the exact fingerprints supplied in the grouped report. The synthetic fixture classification is based on the prior source review and matching grouped findings; the original historical blobs were not independently inspected here. The application tokens are no longer required by the current code. No rule-wide or path-wide exclusions have been introduced. Revoked values remain in historical commits; history was not rewritten, and no remote refs or releases were changed.

## Verification

Run from the repository root:

```bash
~/.local/bin/gitleaks git --redact=100 --no-banner --log-opts="--all" .
```

Expected: zero outstanding historical findings after the 3 exact exceptions are applied. The historical scan must be run locally; Gitleaks and the original Git history are unavailable in the build environment. Repeat a current-source scan and final Bandit/regression checks before release. Do not add exceptions for new findings without investigation.
