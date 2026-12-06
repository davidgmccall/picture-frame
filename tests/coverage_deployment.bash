#!/usr/bin/env bash
# Independent mandatory coverage gate for the standalone deployment helper.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
PYTHON=${PYTHON:-python3}
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
export COVERAGE_FILE="$WORK/.coverage"
export COVERAGE_RCFILE="$PWD/tests/deployment.coveragerc"
"$PYTHON" -m coverage run -m unittest discover -s tests -p test_deployment_helper.py -v 2>&1 | tee "$WORK/tests.log"
if ! grep -qxF OK "$WORK/tests.log" || ! grep -Eq '^Ran [1-9][0-9]* tests? in ' "$WORK/tests.log"; then
    echo "FAIL: Deployment tests did not finish without skips" >&2
    exit 1
fi
"$PYTHON" -m coverage report --fail-under=100
"$PYTHON" -m coverage html -d htmlcov/deployment
