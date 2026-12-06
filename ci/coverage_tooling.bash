#!/usr/bin/env bash
# Independent coverage gate for the offline CI tooling tests.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
PYTHON=${PYTHON:-python3}
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
export COVERAGE_FILE="$WORK/.coverage"
export COVERAGE_RCFILE="$PWD/ci/tooling.coveragerc"
REPORTS=ci-reports/tooling
mkdir -p "$REPORTS"
"$PYTHON" -m coverage run -m unittest discover -s ci -p 'test_*.py' -v 2>&1 | tee "$REPORTS/tests.log"
if ! grep -qxF OK "$REPORTS/tests.log" || ! grep -Eq '^Ran [1-9][0-9]* tests? in ' "$REPORTS/tests.log"; then
    echo 'FAIL: CI tooling tests did not finish without skips' >&2
    exit 1
fi
"$PYTHON" -m coverage report --fail-under=100 ci/application_tests.py ci/dependencies.py ci/supply_chain.py | tee "$REPORTS/coverage.txt"
"$PYTHON" -m coverage html -d "$REPORTS/html"
"$PYTHON" -m coverage xml -o "$REPORTS/coverage.xml"
