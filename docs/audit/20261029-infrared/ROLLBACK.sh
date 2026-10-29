#!/usr/bin/env bash
set -euo pipefail
SCRIPT="${BASH_SOURCE[0]}"
HERE="${SCRIPT%/*}"
if [[ "$HERE" == "$SCRIPT" ]]; then HERE=.; fi
HERE="$(cd -- "$HERE" && pwd)"
"${PYTHON:-python}" "$HERE/rollback.py" "$@"
