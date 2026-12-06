#!/usr/bin/env bash
# Shared post-install Python verification for both CI providers and local runs.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
export PYTHON=${PYTHON:-python3}
REPORTS=ci-reports/verification
mkdir -p "$REPORTS"
run_logged() {
    local log=$1
    shift
    printf '\n+ '; printf '%q ' "$@"; printf '\n'
    "$@" 2>&1 | tee "$REPORTS/$log"
}
run_logged shell-gates.log bash ci/test_verification.bash
run_logged tooling.log bash ci/coverage_tooling.bash
run_logged deployment-tests.log bash tests/test_deploy_webserver.bash
"$PYTHON" -m coverage erase
run_logged application-tests.log "$PYTHON" -m coverage run -m ci.application_tests "$@"
"$PYTHON" -m coverage html
"$PYTHON" -m coverage xml
run_logged application-coverage.txt "$PYTHON" -m coverage report -m --fail-under=100
run_logged deployment-coverage.log bash tests/coverage_deployment.bash
