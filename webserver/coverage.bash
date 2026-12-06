#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
# Explicit production entry points: exclude tests and dependencies by design.
args=()
for source in frame.js frameweb.js rolling-log.js server-config.js; do
    args+=("--test-coverage-include=$source")
done
if ! node -e 'require.resolve("express")' >/dev/null 2>&1; then
    printf '%s\n' 'FAIL: Express is missing; run npm ci in webserver for complete coverage.' >&2
    exit 1
fi
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
node --test --test-reporter=tap --experimental-test-coverage "${args[@]}" \
    --test-coverage-lines=100 --test-coverage-branches=100 --test-coverage-functions=100 \
    --test-coverage-exclude='tests/**' \
    --test-coverage-exclude='node_modules/**' tests/*.test.js 2>&1 | tee "$WORK/tests.log"
for summary in '# fail 0' '# cancelled 0' '# skipped 0' '# todo 0'; do
    if ! grep -qxF "$summary" "$WORK/tests.log"; then
        echo "FAIL: Missing successful TAP summary: $summary" >&2
        exit 1
    fi
done
if ! grep -Eq '^# tests [1-9][0-9]*$' "$WORK/tests.log"; then
    echo 'FAIL: No JavaScript tests reported' >&2
    exit 1
fi
