#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
# Explicit production entry points: exclude tests and dependencies by design.
args=()
for source in frame.js frameweb.js rolling-log.js server-config.js; do
    args+=("--test-coverage-include=$source")
done
if ! node -e 'require.resolve("express")' >/dev/null 2>&1; then
    printf '%s\n' 'Warning: Express is missing; run npm ci in webserver for complete coverage.' >&2
fi
node --test --experimental-test-coverage "${args[@]}" \
    --test-coverage-lines=100 --test-coverage-branches=100 --test-coverage-functions=100 \
    --test-coverage-exclude='tests/**' \
    --test-coverage-exclude='node_modules/**' tests/*.test.js
