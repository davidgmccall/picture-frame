#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
PYTHON=${PYTHON:-python3}

run_python() {
    local command columns
    printf -v command '%q ' "$PYTHON" "$@"
    command="+ ${command% }"
    printf '\n'
    if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
        columns=$(tput cols 2>/dev/null) || columns=${COLUMNS:-80}
        printf '\033[7m%-*s\033[0m\n' "$columns" "$command"
    else
        printf '%s\n' "$command"
    fi
    "$PYTHON" "$@"
}

run_python -m coverage erase
run_python -m coverage run -m unittest discover -s tests -v
run_python -m coverage report -m
run_python -m coverage html


# Run server-side JavaScript tests before launching the application.
printf '\nJavaScript tests and coverage\n'
bash webserver/coverage.bash

run_python -m benchmarks.benchmark_frame
run_python -m benchmarks.benchmark_memory
run_python -m benchmarks.benchmark_stability

xdg-open htmlcov/index.html

run_python picture-frame.py --nopushover
