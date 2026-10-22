#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
: "${PYTHON:?Set PYTHON to the test Python executable}"
"$PYTHON" "$HERE/rollback_copy.py" "${1:?Pass marked independent copy}"
