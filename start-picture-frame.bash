#!/usr/bin/env bash
# Portable foreground launcher; local deployment wrappers are separate.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
PYTHON=${PYTHON:-python3}
if ! command -v -- "$PYTHON" >/dev/null 2>&1; then
    printf 'Python interpreter not found: %s\n' "$PYTHON" >&2
    exit 127
fi
if [[ ! -f picture-frame.py ]]; then
    printf 'Missing application: %s/picture-frame.py\n' "$PWD" >&2
    exit 1
fi
# The Python entry point handles configuration validation; help needs no INI.
export PYTHONPYCACHEPREFIX="${PYTHONPYCACHEPREFIX:-$HOME/.cache/picture-frame/pycache/$(hostname)}"
exec "$PYTHON" picture-frame.py "$@"
