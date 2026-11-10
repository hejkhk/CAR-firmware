#!/usr/bin/env bash
set -eu
PYTHON="${PYTHON:-C:/Users/Administrator/Desktop/407/.venv-test/Scripts/python.exe}"
exec "$PYTHON" "${BASH_SOURCE[0]%/*}/rollback.py" "$@"
