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
if [[ ! -r picture-frame.ini ]]; then
    printf 'Missing or unreadable picture-frame.ini; configure it using picture-frame.ini.example.\n' >&2
    exit 1
fi
exec "$PYTHON" picture-frame.py "$@"
