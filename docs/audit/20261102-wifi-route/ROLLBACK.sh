#!/usr/bin/env bash
set -eu
PYTHON="${PYTHON:-C:/Users/Administrator/Desktop/407/.venv-test/Scripts/python.exe}"
SCRIPT="${BASH_SOURCE[0]//\\//}"
HERE="$(cd -- "$(dirname -- "$SCRIPT")" && pwd)"
exec "$PYTHON" "$HERE/rollback.py" "$@"
