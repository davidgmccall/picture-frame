#!/usr/bin/env bash
# Shared hosted JavaScript verification. Do not use on a live deployed tree.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../webserver"
REPORTS=../ci-reports/javascript
mkdir -p "$REPORTS"
npm ci --ignore-scripts --no-audit --no-fund 2>&1 | tee "$REPORTS/install.log"
node -p 'require.resolve("express")'
npm run coverage 2>&1 | tee "$REPORTS/coverage.txt"
# Keep audit JSON valid; stderr is captured independently.
if ! npm audit --audit-level=low --json 2>"$REPORTS/audit-errors.log" | tee "$REPORTS/npm-audit.json"; then
    cat "$REPORTS/audit-errors.log" >&2
    exit 1
fi
cat "$REPORTS/audit-errors.log" >&2
